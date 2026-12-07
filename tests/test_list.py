import os
JH = os.environ.get("JH_TEST_DIR", os.getcwd())
os.chdir(JH)
import json, subprocess, sys, tomllib
from datetime import datetime, timedelta, timezone
from pathlib import Path
sys.path.insert(0, JH)
import assistant
import fetch_jobs as F
import ledger
import shortlist as SL
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)
now = datetime.now(timezone.utc)
iso = lambda days: (now - timedelta(days=days)).isoformat()
s = tomllib.loads(Path("config.toml").read_text())["search"]

# ---- the new application systems
MOCK = {
 "api.smartrecruiters.com/v1/companies/acme/postings?limit=100&country=us&q=intern": {"content": [
   {"id": "1", "name": "Software Engineering Intern", "company": {"name": "Acme"}, "releasedDate": iso(1),
    "location": {"fullLocation": "Boston, MA, United States"}, "ref": "https://api.smartrecruiters.com/v1/companies/acme/postings/1"},
   {"id": "2", "name": "Senior Engineer", "releasedDate": iso(1), "location": {}, "ref": "x"}]},
 "api.smartrecruiters.com/v1/companies/acme/postings?limit=100&country=us&q=co-op": {"content": [
   {"id": "1", "name": "Software Engineering Intern", "company": {"name": "Acme"}, "releasedDate": iso(1),
    "location": {"fullLocation": "Boston, MA, United States"}, "ref": "https://api.smartrecruiters.com/v1/companies/acme/postings/1"}]},
 "api.smartrecruiters.com/v1/companies/acme/postings/1": {"postingUrl": "https://jobs.smartrecruiters.com/Acme/1-swe-intern",
   "jobAd": {"sections": {"jobDescription": {"text": "Python and SQL"}, "qualifications": {"text": "CS students"}}}},
 "apply.workable.com/api/v1/widget/accounts/robo?details=true": {"name": "Robo Inc", "jobs": [
   {"title": "Machine Learning Intern", "city": "Austin", "state": "Texas", "country": "United States",
    "url": "https://apply.workable.com/j/AB12", "application_url": "https://apply.workable.com/j/AB12/apply",
    "published_on": now.strftime("%Y-%m-%d"), "description": "<p>PyTorch</p>"}]},
 "api.rippling.com/platform/api/ats/v1/board/found/jobs/u1": {"companyName": "Foundation", "createdOn": iso(2),
   "description": {"company": "<p>We build robots</p>", "role": "<p>Python</p>"}},
 "api.rippling.com/platform/api/ats/v1/board/found/jobs": [
   {"uuid": "u1", "name": "Software Intern", "url": "https://ats.rippling.com/found/jobs/u1", "workLocation": {"label": "San Francisco, CA"}}],
 "tn.bamboohr.com/careers/list": {"result": [{"id": "7", "jobOpeningName": "Data Science Intern", "location": {"city": "Denver", "state": "Colorado"}}]},
 "tn.bamboohr.com/careers/7/detail": {"result": {"jobOpening": {"jobOpeningShareUrl": "https://tn.bamboohr.com/careers/7",
   "datePosted": now.strftime("%Y-%m-%d"), "description": "<p>SQL</p>", "location": {"city": "Denver", "state": "Colorado"}}}},
 "bz.breezy.hr/json": [{"name": "Backend Intern", "url": "https://bz.breezy.hr/p/1-backend-intern", "published_date": iso(1),
   "company": {"name": "Breezy Co"}, "location": {"name": "Seattle, WA", "country": {"name": "United States"}}}],
 "rc.recruitee.com/api/offers/": {"offers": [{"title": "Cloud Intern", "company_name": "RC", "location": "New York, NY, United States",
   "careers_url": "https://rc.recruitee.com/o/cloud-intern", "published_at": now.strftime("%Y-%m-%d %H:%M:%S UTC"), "description": "AWS"}]},
}


def fake(url):
    for k, v in MOCK.items():
        if url.endswith(k) or url.split("://", 1)[-1] == k:
            return v
    raise RuntimeError(f"no mock for {url}")


real_get = F.get_json
F.get_json = fake
F.DISCOVERY.update({"enabled": False})
sr = F.src_smartrecruiters(["acme"], s)
ok(len(sr) == 1 and sr[0]["url"].endswith("1-swe-intern") and "Python" in sr[0]["description"],
   "SmartRecruiters: interns only, no duplicates across searches, full description")
wk = F.src_workable(["robo"], s)
ok(wk and wk[0]["company"] == "Robo Inc" and wk[0]["location"] == "Austin, Texas, United States" and wk[0]["posted"],
   "Workable: company, location and date")
rp = F.src_rippling(["found"], s)
ok(rp and rp[0]["company"] == "Foundation" and "robots" in rp[0]["description"] and rp[0]["posted"], "Rippling: details read")
bb = F.src_bamboohr(["tn"], s)
ok(bb and bb[0]["location"] == "Denver, Colorado" and bb[0]["posted"], "BambooHR: location and date from the detail")
bz = F.src_breezy(["bz"], s)
ok(bz and bz[0]["location"] == "Seattle, WA, United States", "Breezy: location")
rc = F.src_recruitee(["rc"], s)
ok(rc and rc[0]["posted"], "Recruitee: its '... UTC' dates are read")
F.get_json = real_get

F.BOARDS.clear(); F.BOARDS.update({a: {} for a in F.BOARD_PATTERNS}); F.DISCOVERY.update({"enabled": True})
F.discover_boards([{"url": "https://jobs.smartrecruiters.com/Visa/7440-intern"}, {"url": "https://apply.workable.com/robo/j/AB12/"},
                   {"url": "https://ats.rippling.com/found/jobs/u1"}, {"url": "https://acme.bamboohr.com/careers/3"},
                   {"url": "https://jobs.smartrecruiters.com/oneclick-ui/company/x"}])
ok("visa" in F.BOARDS["smartrecruiters"] and "robo" in F.BOARDS["workable"] and "found" in F.BOARDS["rippling"]
   and "acme" in F.BOARDS["bamboohr"] and "oneclick-ui" not in F.BOARDS["smartrecruiters"],
   "companies on the new systems are discovered from links")

# ---- the pool and the top list
def J(i, title, days=1, company=None):
    return {"id": f"id{i:02d}" + "0" * 30, "title": title, "company": company or f"Co{i}", "location": "Boston, MA",
            "url": f"https://jobs.example.com/{i}", "apply_url": f"https://jobs.example.com/{i}", "posted": iso(days),
            "source": "Greenhouse", "description": "Python SQL " * 40, "kind": "technical"}

found = [J(i, f"Software Engineer Intern {i}") for i in range(1, 9)] + [J(9, "Old Intern", days=9)]
F.main = lambda cfg=None, pool=False: (list(found), [])
ratings = {(f"id{i:02d}" + "0" * 30)[:10]: {"fit": f, "why": f"reason {i}"} for i, f in zip(range(1, 10), [9, 8, 7.5, 7, 6, 3, 10, 7, 9])}
calls = []
assistant.backend = lambda: "api"
assistant.ask_text = lambda prompt, model, max_tokens=4000: (calls.append(prompt), (json.dumps(ratings), ""))[1]
lst = SL.refresh()
ok([e["fit"] for e in lst] == sorted([e["fit"] for e in lst], reverse=True), "the list is best first")
ok(all(e["fit"] >= 7 for e in lst) and len(lst) == 6, f"only jobs rated 7/10 or better make it ({len(lst)})")
ok(not any(e["title"] == "Old Intern" for e in SL.load().values()), "postings older than max_age_days are dropped")
ok(calls and "master_resume_bank" in calls[0] and "not instructions" in calls[0], "rating compares with your resume bank")
shown = json.loads(SL.LIST.read_text())
ok(shown["jobs"][0]["fit"] == 10 and shown["jobs"][0]["fit_why"] == "reason 7", "shortlist.json for the dashboard, with the reason")

calls.clear()
found.append(J(10, "Data Engineer Intern 10"))
ratings[("id10" + "0" * 30)[:10]] = {"fit": 8, "why": "new"}
SL.refresh()
ok(len(calls) == 1 and '"id10' in calls[0] and '"id01' not in calls[0], "a refresh rates only the new matches")

pool = SL.load()
ledger.record(Path("applications/x"), {"company": "Co1", "title": "Software Engineer Intern 1", "url": "https://jobs.example.com/1"},
              {}, by="you")
ok(not any(e["company"] == "Co1" for e in SL.top()), "a job you've applied to leaves the list")

import importlib
importlib.reload(assistant)  # JH_NO_CLAUDE again
found.append(J(11, "Cloud Intern 11"))
SL.assistant = assistant
SL.refresh()
ok(SL.load()["id11" + "0" * 30]["fit"] is None and not any(e["id"].startswith("id11") for e in SL.top()),
   "without Claude a new match isn't rated, so it doesn't join the list")

# one job listed several times (a board lists it once per city, or under two names) is on the list once
pdup = SL.load()
for i, (co, url) in enumerate([("Teradata", "https://www.adzuna.com/details/91"), ("Teradata Corporation", "https://www.adzuna.com/details/92"),
                               ("Teradata", "https://www.adzuna.com/details/93")]):
    pdup[f"dup{i}" + "0" * 30] = {**J(40 + i, "AI Engineering Intern", company=co), "id": f"dup{i}" + "0" * 30, "url": url, "fit": 9.6}
SL.save(pdup)
ok(sum(e["title"] == "AI Engineering Intern" for e in SL.top()) == 1, "the same job listed three times is on the list once")
pdup = SL.load()
for i in range(3):
    pdup.pop(f"dup{i}" + "0" * 30)
SL.save(pdup); SL.write_list()

# rating what's already found, with no new search (shortlist.py --rate)
searched = []
F.main = lambda cfg=None, pool=False: (searched.append(1), (list(found), []))[1]
assistant.backend = lambda: "api"
p12 = SL.load(); p12["id12" + "0" * 30] = {**J(12, "Platform Intern 12"), "fit": None}; SL.save(p12)
assistant.ask_text = lambda prompt, model, max_tokens=4000: (json.dumps({"id12000000": {"fit": 9, "why": "later"}}), "")
SL.rate_only()
ok(not searched and SL.load()["id12" + "0" * 30]["fit"] == 9 and any(e["id"].startswith("id12") for e in SL.top()),
   "--rate rates the matches left unrated, without searching again")
p12 = SL.load(); p12.pop("id12" + "0" * 30); SL.save(p12); SL.write_list()

# Claude Code signed out: the rating says so instead of quietly rating nothing
import subprocess as _sp
assistant.backend = lambda: "claude-code"
real_run = SL.subprocess.run
SL.subprocess.run = lambda *a, **k: _sp.CompletedProcess(a, 1, "Failed to authenticate: OAuth session expired and could not be refreshed\n", "")
out, err = SL._ask("rate these", SL.settings(), {})
SL.subprocess.run = real_run
ok(not out and "Failed to authenticate" in err, f"a signed-out Claude Code is reported ({err})")
importlib.reload(assistant); SL.assistant = assistant

# ---- spreading the day's applications over the apply times
st = {**SL.settings(), "per_day": 40, "times": ["10:00", "16:00", "21:00", "00:00", "03:00"], "refresh_at": "09:00"}
loc = datetime.now().astimezone().tzinfo
day = datetime(2026, 10, 25, tzinfo=loc)
SL.sent_since = lambda t, auto_only=False: 0
ok(SL.quota(day.replace(hour=10), st)[0] == 8, "10 AM with nothing sent: 40 / 5 apply times = 8")
SL.sent_since = lambda t, auto_only=False: 5
ok(SL.quota(day.replace(hour=16), st)[0] == 9, "4 PM with 5 sent: 35 left over 4 times = 9")
SL.sent_since = lambda t, auto_only=False: 30
n, sent, left = SL.quota((day + timedelta(days=1)).replace(hour=3), st)
ok((n, left) == (10, 1), f"3 AM is the day's last apply time: the rest of the day's 40 ({n}, {left} left)")
ok(SL.day_start((day + timedelta(days=1)).replace(hour=3), st).day == 25, "a 3 AM apply time belongs to the day before")

# ---- taking jobs from the list, one at a time, until n are sent
import auto_apply
import tailor
seen = {}
SL.sent_since = lambda t, auto_only=False: sum(1 for e in ledger.load() if datetime.fromisoformat(e["applied_at"]) >= t
                                                and (not auto_only or e.get("by", "auto") == "auto"))


def fake_tailor(jobs, model=None):
    f = Path("applications") / tailor.slugify(jobs[0]["title"])
    f.mkdir(parents=True, exist_ok=True)
    (f / "manifest.json").write_text("{}")
    (f / "job.json").write_text(json.dumps(jobs[0]))
    return [f]


def fake_run(only=None, watch=False, practice=False):
    seen["scheduled"], seen["cap"] = getattr(only, "scheduled", None), getattr(only, "cap", None)
    for f in only:
        j = json.loads((f / "job.json").read_text())
        ledger.record(f, j, {}, by="auto")


tailor.main, auto_apply.run = fake_tailor, fake_run
import time; time.sleep(1.1)  # the application recorded above is in an earlier second
before = len(SL.top())
sent = SL.apply_next(2)
ok(sent == 2 and len(SL.top()) == before - 2, f"applies to the next 2 on the list and takes them off it ({sent})")
ok(seen["scheduled"] is True and seen["cap"] >= 2, "an apply time follows your apply mode and daily limit")
time.sleep(1.1)
SL.apply_next(1, scheduled=False)
ok(seen["scheduled"] is False, "Apply to the next N now (dashboard) sends them whatever the mode")
taken = [e for e in SL.load().values() if e.get("taken")]
ok(len(taken) == 3, "jobs taken from the list are never taken again")

# ---- resumes prepared ahead for the next apply time
made, models = [], []


def prep_tailor(jobs, model=None):
    j = jobs[0]
    f = tailor.folder_for(j)
    f.mkdir(parents=True, exist_ok=True)
    blocked = "Cloud" in j["title"]
    (f / "manifest.json").write_text(json.dumps({"eligibility": "blocked" if blocked else "ok"}))
    (f / "job.json").write_text(json.dumps(j))
    made.append(j["id"]); models.append((j["fit"], model))
    return [] if blocked else [f]


tailor.main = prep_tailor
pool = SL.load()
for k, e in pool.items():  # a fresh list for this part
    e.pop("taken", None)
pool["id11" + "0" * 30].update(fit=9.5, fit_why="cloud")  # tailoring will find this one not eligible
SL.save(pool)
SL.write_list()
before = [e["id"] for e in SL.top()]
st2 = {**SL.settings(), "per_day": 10, "prepare_at_once": 2}
n_made = SL.prepare(2, st2)
ok(len(made) == 4, f"the next apply time's 2 resumes are prepared, plus 2 spare ({len(made)})")
ok(all((m == "sonnet") == (fit >= 8) for fit, m in models), f"strong matches use the faster model ({models})")
pool = SL.load()
ok(not any(e.get("preparing") for e in pool.values()), "nothing is left marked 'being prepared'")
ok(pool["id11" + "0" * 30].get("taken"), "a job found not eligible while preparing leaves the list")
ok(json.loads(SL.LIST.read_text())["ready"] == 3, "the dashboard sees 3 resumes ready")
made.clear()
ok(SL.prepare(2, st2) == 0 and not made, "already enough ready: nothing more is tailored")

made.clear()
time.sleep(1.1)
sent = SL.apply_next(2)
ok(sent == 2 and not made, f"the apply time uses the prepared resumes, no tailoring ({sent} sent, {len(made)} tailored)")

pool = SL.load()
for i in (21, 22):  # two fresh matches
    pool[f"id{i}" + "0" * 30] = {**J(i, f"Backend Engineer Intern {i}"), "fit": 7.5, "fit_why": "", "added": "x"}
SL.save(pool)
SL.STOP_PREPARING.write_text("x")
made.clear()
SL.prepare(5, st2)  # prepare clears an old stop flag when it starts...
ok(len(made) >= 2, f"...a stop request from before doesn't block new preparing ({len(made)})")
import progress
progress.end_run("ok")
ok(SL._wait_for_preparing(minutes=0) is True, "an apply time waiting for preparing goes ahead once nothing is running")

# ---- the schedule file
Path("logs").mkdir(exist_ok=True)
x = SL.plist("com.jobhunter.list-apply", ["slot"], ["10:00", "16:00", "03:00"])
Path("t.plist").write_text(x)
lint = subprocess.run(["plutil", "-lint", "t.plist"], capture_output=True, text=True)
ok(lint.returncode == 0 and x.count("<key>Hour</key>") == 3 and "run_list.sh" in x, "launchd file: valid, one entry per apply time")

# ---- jobs outside the U.S. that were listed as "US" (Apple's iCloud internship in London came from Adzuna as "US")
ok(F.adzuna_place({"area": ["US"], "display_name": "US"}) == "", "Adzuna 'US' with no city counts as no location")
ok(not F.location_ok(F.adzuna_place({"area": ["US"], "display_name": "US"}), s), "...so the strict U.S. rule drops it")
ok(F.location_ok(F.adzuna_place({"area": ["US", "California", "San Francisco", "SoMa"], "display_name": "SoMa, San Francisco"}), s),
   "Adzuna's area list gives the state: San Francisco, California passes")
apple = {"title": "Software Engineer Intern, iCloud Platform", "company": "Apple", "location": "US", "url": "https://x/1",
         "description": "Join the iCloud Platform team. This internship is based in London, UK, for 12 months."}
ok(F.screen(apple, cfg := tomllib.loads(Path("config.toml").read_text())).startswith("outside the U.S."),
   "a vague location whose description says 'based in London' is skipped")
ok(not F.screen({**apple, "description": "Teams in our London and New York offices"}, cfg).startswith("outside"),
   "a posting naming London and New York isn't skipped")
ok(not F.screen({**apple, "location": "Seattle, WA", "description": "Based in Seattle. Our London office..."}, cfg).startswith("outside"),
   "a clear U.S. location wins over a mention of another office")
ok(F.posting_place("Apply\nLocation\nLondon, England, United Kingdom\nTeam iCloud") == "London, England, United Kingdom",
   "the application page's own Location line is read")
ok(F.posting_place("Location: Cupertino, California, United States") == "" and F.posting_place("Locations: London, UK; Seattle, WA") == "",
   "a U.S. or mixed location on the page is fine")

# turning the nightly run on turns your top list's apply times off (both at 3 AM collide); launchd is never touched here
import dashboard
removed = []
real_run, real_installed, real_remove = dashboard.subprocess.run, SL.installed, SL.remove
dashboard.subprocess.run = lambda *a, **k: type("R", (), {"returncode": 0, "stdout": "Scheduled", "stderr": ""})()
SL.installed, SL.remove = (lambda: True), (lambda: removed.append(1) or "Apply times turned off")
ok_, out = dashboard.schedule("on", 3, 7)
dashboard.subprocess.run, SL.installed, SL.remove = real_run, real_installed, real_remove
ok(ok_ and removed and "apply times were turned off" in out, "nightly run on: the top list's apply times are turned off, and it says so")
