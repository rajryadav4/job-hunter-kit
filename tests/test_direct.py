import os
JH = os.environ.get("JH_TEST_DIR", os.getcwd())
os.chdir(JH)
import json, sys, tomllib
from datetime import datetime, timedelta, timezone
from pathlib import Path
sys.path.insert(0, JH)
import fetch_jobs as F
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)
cfg = tomllib.loads(Path("config.toml").read_text())
s = cfg["search"]
now = datetime.now(timezone.utc)
iso = (now - timedelta(days=1)).isoformat()

ok(F.same_title("Software Engineer Intern (Summer 2027)", "Software Engineer, Intern") and
   not F.same_title("Software Engineer Intern", "Data Science Intern"), "same job title across sites, not a different role")
ok(F.company_key("Scale AI, Inc.") == "scaleai" and F.company_key("The Walt Disney Company") == "waltdisney", "company names compared without Inc./Company")

# the job boards' pages and the companies' own boards
API = {
 "boards-api.greenhouse.io/v1/boards/acme/jobs": {"jobs": [
    {"id": 7, "title": "Software Engineer Intern", "absolute_url": "https://acme.com/jobs?gh_jid=7", "location": {"name": "Boston, MA"},
     "first_published": iso}]},
 "boards-api.greenhouse.io/v1/boards/acme/jobs/7": {"content": "Python, SQL and AWS. " * 30},
 "boards-api.greenhouse.io/v1/boards/scaleai/jobs": {"jobs": [
    {"id": 9, "title": "Machine Learning Intern", "absolute_url": "https://scale.com/jobs?gh_jid=9", "location": {"name": "San Francisco, CA"},
     "first_published": iso}]},
 "boards-api.greenhouse.io/v1/boards/scaleai/jobs/9": {"content": "PyTorch. " * 50},
 "boards-api.greenhouse.io/v1/boards/verkadaish/jobs": {"jobs": [
    {"id": 11, "title": "Backend Software Engineering Intern 2027", "absolute_url": "https://boards.greenhouse.io/verkadaish/jobs/11",
     "location": {"name": "San Mateo, CA"}, "first_published": (now - timedelta(days=62)).isoformat()}]},
 "boards-api.greenhouse.io/v1/boards/verkadaish/jobs/11": {"content": "Go and Python. " * 30},
}
PAGES = {"https://www.themuse.com/jobs/lever-co/1": '<a href="https://jobs.lever.co/leverco/abc-123">Apply on company site</a>',
         "https://www.themuse.com/jobs/wd-co/2": '<a href="https://wdco.wd5.myworkdayjobs.com/en-US/careers/job/x_R1">Apply</a>'}
asked = []


def fake_json(url):
    asked.append(url)
    for k, v in API.items():
        if url.split("://", 1)[1].split("?")[0] == k:
            return v
    raise RuntimeError("404")


F.get_json = fake_json
F._get_html = lambda url: PAGES[url] if url in PAGES else (_ for _ in ()).throw(RuntimeError("403"))
F.BOARDS.clear(); F.BOARDS.update({a: {} for a in F.BOARD_PATTERNS}); F.BOARDS["greenhouse"]["acme"] = {"first_seen": "", "fails": 0}
F.DISCOVERY.clear(); F.DISCOVERY.update({"enabled": True})
J = lambda src, company, title, url, loc="US": {**F.job(src, company, title, loc, url, now - timedelta(days=1), "short"), "id": "x" + title[:5]}

r = F.direct_link(J("Adzuna", "Acme Inc.", "Software Engineer Intern (Summer 2027)", "https://www.adzuna.com/details/1"), s)
ok(r.get("direct") and r["source"] == "Greenhouse" and r["apply_url"].endswith("/acme/jobs/7") and r["via"] == "Adzuna",
   "an Adzuna listing is found on the company's own Greenhouse board")
ok(r["location"] == "Boston, MA" and "Python" in r["description"] and r["id"] == "xSoftw",
   "...with the company's location and description, and the same id")
ok(not any("adzuna" in u for u in asked), "Adzuna's own page is never opened (it turns away automated browsers)")

r = F.direct_link(J("Adzuna", "Scale AI", "Machine Learning Intern", "https://www.adzuna.com/details/2"), s)
ok(r.get("direct") and "scaleai" in r["apply_url"], "a company with no known board: its name is tried as a board")
ok("scaleai" in F.BOARDS["greenhouse"], "...and the board found is remembered for the daily search")

r = F.direct_link(J("Adzuna", "Verkadaish", "Backend Software Engineering Intern 2027", "https://www.adzuna.com/details/4"), s)
ok(r.get("own_rejected") and not r.get("board_only"),
   "a board listing whose company posting is two months old is dropped, not kept with the board's fresh date")

r = F.direct_link(J("Adzuna", "Nobody Corp", "Data Intern", "https://www.adzuna.com/details/3"), s)
ok(r.get("board_only") and not r.get("direct"), "no company board: marked as only on the job board")

r = F.direct_link(J("The Muse", "Lever Co", "Backend Intern", "https://www.themuse.com/jobs/lever-co/1"), s)
ok(r.get("direct") and r["apply_url"] == "https://jobs.lever.co/leverco/abc-123", "The Muse's page: its link to the company's form is used")

r = F.direct_link(J("The Muse", "WD Co", "Cloud Intern", "https://www.themuse.com/jobs/wd-co/2"), s)
ok(F.screen(r, cfg).startswith("account required"), "a board page that leads to Workday: the job is screened out before tailoring")

g = J("Greenhouse", "Acme", "Software Engineer Intern", "https://job-boards.greenhouse.io/acme/jobs/7")
ok(F.direct_link(g, s) is g, "a company's own posting is left as it is")

# the top list leaves board-only jobs out unless you turn them on
import shortlist as SL
pool = {"a": {**J("Adzuna", "Nobody", "Data Intern", "https://www.adzuna.com/details/3"), "id": "a", "fit": 9, "board_only": True,
              "location": "Boston, MA"},
        "b": {**J("Greenhouse", "Acme", "Software Engineer Intern", "https://job-boards.greenhouse.io/acme/jobs/7"), "id": "b", "fit": 8,
              "location": "Boston, MA"}}
st = SL.settings()
ok([e["id"] for e in SL.top(pool, st)] == ["b"], "a board-only job stays out of the top list")
ok([e["id"] for e in SL.top(pool, {**st, "board_only": True})] == ["a", "b"], "...unless board_only = true")

# ---- through a whole search: an Adzuna listing found on the company's board is ranked like any other job
# (it crashed with KeyError 'score' on Oct 24, 2026: the company's version had no keyword score)
import importlib
F2 = importlib.reload(F)
F2.get_json = fake_json
F2._get_html = lambda url: (_ for _ in ()).throw(RuntimeError("403"))
Path("data/boards.json").write_text(json.dumps({"greenhouse": {"acme": {"first_seen": "", "last_checked": "", "fails": 0}}}))
for f in ("data/seen.json", "data/first_seen.json"):
    Path(f).unlink(missing_ok=True)
listing = {**F2.job("Adzuna", "Acme Inc.", "Software Engineer Intern", "Boston, Massachusetts, US", "https://www.adzuna.com/details/9",
                    now - timedelta(days=1), "Python internship")}
F2.SOURCES = [("adzuna", lambda c, s_: [dict(listing)])]
cfg2 = {**cfg, "sources": {"adzuna": {"enabled": True}}, "discovery": {"enabled": False}}
try:
    picked, _ = F2.main(cfg2, pool=True)
    crashed = None
except Exception as e:
    picked, crashed = [], e
ok(crashed is None, f"a whole search with a listing found on the company's board doesn't crash ({crashed!r})")
ok(picked and picked[0]["source"] == "Greenhouse" and picked[0]["via"] == "Adzuna" and picked[0].get("fit_score"),
   "it's ranked and kept as the company's own posting")
