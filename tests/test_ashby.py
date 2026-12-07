import os
JH = os.environ.get("JH_TEST_DIR", os.getcwd())
os.chdir(JH)
import inspect, json, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
sys.path.insert(0, JH)
import ashby_list as A
import fetch_jobs as F
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)
iso = lambda d: (datetime.now(timezone.utc) - timedelta(days=d)).isoformat()
addr = lambda c: {"postalAddress": {"addressCountry": c}}

ok(A.is_us({"location": "London", "address": addr("United Kingdom"), "secondaryLocations": [{"location": "Remote (US)", "address": addr("United States")}]}),
   "a job with any U.S. location counts as U.S.")
ok(A.is_us({"location": "San Francisco, CA"}) and not A.is_us({"location": "Toronto, Canada", "address": addr("Canada")}),
   "U.S. from the place name; Canada is not")

board = {"acme": {"jobs": [
    {"title": "Software Engineer Intern", "location": "New York, NY", "address": addr("USA"), "publishedAt": iso(3), "isListed": True,
     "isRemote": True, "jobUrl": "https://jobs.ashbyhq.com/acme/1", "applyUrl": "https://jobs.ashbyhq.com/acme/1/application",
     "descriptionPlain": "Build things.", "compensation": {"compensationTierSummary": "$45 – $55 / hr"},
     "secondaryLocations": [{"location": "Austin, TX", "address": addr("USA")}]},
    {"title": "Senior Staff Engineer", "location": "Boston, MA", "address": addr("USA"), "publishedAt": iso(200), "isListed": True},
    {"title": "Data Intern", "location": "Berlin", "address": addr("Germany"), "publishedAt": iso(1), "isListed": True}]},
    "oldco": {"jobs": [{"title": "Analyst", "location": "Denver, CO", "address": addr("USA"), "publishedAt": iso(400)}]},
    "euco": {"jobs": [{"title": "Intern", "location": "Paris", "address": addr("France"), "publishedAt": iso(2)}]}}
calls = []


def fake(url, timeout=40):
    calls.append(url)
    slug = url.split("/job-board/")[1].split("?")[0]
    if slug not in board:
        raise OSError("404")
    return json.dumps(board[slug])


A._fetch = fake
c = A.check("acme", "Acme Inc", 90)
ok(c == {"slug": "acme", "name": "Acme Inc", "jobs": 3, "us_jobs": 2, "us_recent": 1, "early_career": 1, "with_pay": 1,
         "last_posted": iso(3)[:10]}, f"a company's check: U.S. jobs, recent ones, early-career, pay ({c})")
ok("includeCompensation=true" in calls[0], "the check asks Ashby for pay ranges")
ok(A.check("gone") is None, "a board that's gone: None")
A.candidates = lambda: {"acme": "Acme Inc", "oldco": "", "euco": "", "gone": ""}
d = A.build(workers=2)
ok([x["slug"] for x in d["companies"]] == ["acme"] and d["boards_alive"] == 3 and d["candidates"] == 4,
   "the list keeps only companies with a U.S. job posted lately")
ok(A.slugs() == ["acme"] and not A.stale({"recheck_days": 7}), "the search reads the list; a fresh list isn't rechecked")
s = A.status()
ok(s["companies"] == 1 and s["us_jobs"] == 2 and s["top"][0]["name"] == "Acme Inc", "status for the Find jobs tab")

F.get_json = lambda url: (calls.append(url), json.loads(fake(url)))[1]
F.ASHBY_LIST.update(enabled=True)
F.DISCOVERY["enabled"] = False
srch = {"title_must_include": ["intern"], "keywords": []}
board["notion"] = {"jobs": []}
got = F.src_ashby(["notion"], srch)
ok(any("/job-board/notion?" in u for u in calls) and any("/job-board/acme?" in u for u in calls), "a search reads your companies and every listed one")
j = next(x for x in got if x["title"] == "Software Engineer Intern")
ok(j["company"] == "Acme Inc" and "Austin, TX" in j["location"] and "Remote" in j["location"], f"the job: company name, every place ({j['location']})")
ok(j["description"].endswith("Compensation: $45 – $55 / hr") and j["apply_url"].endswith("/application"), "the pay range rides along in the posting text")
ok(not any(x["title"] == "Senior Staff Engineer" for x in got), "your title rules still apply")

cfg = Path("config.toml").read_text()
import dashboard, webapp
ok('"ashby": [PY, "ashby_list.py", "--search"]' in inspect.getsource(dashboard) and '"/api/app/ashby"' in inspect.getsource(dashboard.H.app_get),
   "the dashboard runs the Ashby search and serves its status")
ok(webapp.ashby()["companies"] == 1, "webapp: the Ashby section's data")
html = Path("app.html").read_text()
ok('id="abSearch"' in html and "function renderAshby" in html and "renderAshby();" in html.split("async function renderFind")[1],
   "Find jobs has the Ashby section")
ok("ashby_list.stale()" in inspect.getsource(__import__("shortlist").refresh), "the daily search rechecks a week-old list first")
