import os
JH = os.environ.get("JH_TEST_DIR", os.getcwd())
os.chdir(JH)
import re, subprocess, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
sys.path.insert(0, JH)
import fetch_jobs as F
import webapp
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)
iso = lambda d: (datetime.now(timezone.utc) - timedelta(days=d)).isoformat()
s = {"keywords": ["software", "data"], "title_must_include": ["software engineer intern"]}


def job(title, source="Lever", posted=None, location="Toronto, Canada", description=""):
    return {"title": title, "url": "https://jobs.example.com/x", "source": source, "posted": posted or iso(1),
            "location": location, "description": description}


F.COLLECT.update(all=True, max_age_days=30)
ok(F.title_ok("Mechanical Engineering Co-op", s) and F.title_ok("New Grad Data Analyst", s) and F.title_ok("Junior Developer", s),
   "collect mode: every early-career title in every field")
ok(not F.title_ok("Senior Software Engineer Intern Mentor", s) and not F.title_ok("Software Engineer", s),
   "collect mode: senior and plain experienced titles stay out")
ok(F.score(job("Mechanical Engineering Intern"), s) >= 1, "collect mode: kept whatever its place or field")
ok(F.score(job("Software Engineer Intern"), s) > F.score(job("Mechanical Engineering Intern"), s), "your keywords still rank jobs higher")
ok(F.score(job("Data Intern", posted=iso(400)), s) >= 1, "collect mode: kept however old (you filter by Posted on the page)")
ok(F.score(job("Staff Engineer", source="GitHub: lists"), s) == 0, "a senior title leaves even from the GitHub lists")
ok(F.score(job("Data Intern", source="GitHub SimplifyJobs", posted=iso(90)), s) >= 1, "a GitHub list's open listing stays however old")
listing = [{"title": "SWE Intern", "company_name": "Acme", "locations": ["Austin, TX"], "url": "https://x.example/1", "date_posted": 1700000000,
            "terms": ["Spring 2027"], "active": True},
           {"title": "Old Intern", "company_name": "Beta", "locations": [], "url": "https://x.example/2", "active": False}]
real_get = F.get_json
F.get_json = lambda url: listing
got = F.src_github({"repos": [{"name": "SimplifyJobs/Summer2027-Internships", "exclude_terms": ["Spring 2027"]}]}, s)
ok([j["company"] for j in got] == ["Acme"] and got[0]["terms"] == ["Spring 2027"],
   "collect mode: every open GitHub listing, whatever its term (closed ones still leave), with its terms")
F.COLLECT.update(all=False)
ok(F.src_github({"repos": [{"name": "SimplifyJobs/Summer2027-Internships", "exclude_terms": ["Spring 2027"]}]}, s) == [],
   "collect mode off: exclude_terms again")
F.get_json = real_get
ok(not F.title_ok("Mechanical Engineering Co-op", s), "collect mode off: your title rules again")

ok(webapp.season({"terms": ["Summer 2027"]}) == ["Summer 2027"] and webapp.season({"title": "Data Intern (Fall '26)"}) == ["Fall 2026"]
   and webapp.season({"title": "Data Intern"}) == [], "season: from the list's terms, else the title")
import inspect, shortlist
src = inspect.getsource(shortlist.refresh)
ok("listed_at=now" in src and '(ledger.age_days(e["listed_at"]) or 0) > 3' in src, "a GitHub listing leaves 3 days after its list drops it")

ok(webapp.job_type({"title": "Software Engineering Co-op"}) == "Internship & co-op"
   and webapp.job_type({"title": "Summer Intern"}) == "Internship & co-op", "internships and co-ops are one job type")
ok(webapp.job_type({"title": "New Grad Software Engineer"}) == "New grad & entry level"
   and webapp.job_type({"title": "Software Engineer I"}) == "New grad & entry level", "new grad and entry level")
ok(webapp.job_type({"title": "Program Coordinator"}) == "Other", "anything else is Other")
ok(webapp.job_fields({"title": "Mechanical Engineering Intern"}) == ["Mechanical & manufacturing"], "field: mechanical")
ok("Software & CS" in webapp.job_fields({"title": "Backend Developer Intern"}), "field: software & CS")
ok("Data & AI/ML" in webapp.job_fields({"title": "Machine Learning Intern"}), "field: data & AI/ML")
ok(webapp.job_fields({"title": "Intern", "description": "Join our civil engineering team"}) == ["Civil & construction"],
   "a title with no field reads the start of the posting")
ok(webapp.job_fields({"title": "Intern"}) == ["Other"], "no field found: Other")
ok(webapp._region({"location": "Remote, US"}) == "Remote" and webapp._region({"location": "Austin, TX"}) == "U.S."
   and webapp._region({"location": "London, United Kingdom"}) == "Outside U.S." and webapp._region({"location": ""}) == "Not listed",
   "region: remote, U.S., outside the U.S., not listed")
ok(webapp.match_pct({"fit": 8.4, "score": 84}) == (84, True), "a rated job: Claude's match")
ok(webapp.match_pct({"fit": None, "fit_score": 30}) == (74, False) and webapp.match_pct({"fit": None})[0] == 20,
   "an unrated job: an estimate from shared skills, marked")

html = Path("app.html").read_text()
flt = html.split("/* ---------- filters")[1].split("/* ---------- job cards")[0]
ok(all(f'"{x}"' in flt for x in ("Internship & co-op", "Software & CS", "Mechanical & manufacturing")), "filter choices: job type and field")
ok(all(re.search(rf"\[{h}, \"[^\"]+\"\]", flt) for h in (1, 6, 24, 168)), "Posted: last hour, 6 hours, 24 hours, 7 days")
ok("All filters" in flt and "Clear all" in flt and "function allFilters" in flt and "function filtered" in flt,
   "a chip row, All filters and Clear all")
ok("F.noCitizens && j.facts?.citizens_only" in flt, "Hide citizens-only uses the posting's citizens-only fact, not a word match")
ok("function SEASONS" in flt and 'chipDD("seasons"' in flt and 'sec("season", "Season"' in flt and "F.seasons.includes(\"Not listed\")" in flt,
   "a Season filter (Summer 2027, Fall 2026..., Not listed) in the chip row and All filters")
ok('"hideDone"' in flt and "F.hideDone && (j.applied || j.closed)" in flt and "hideDone: false" in flt,
   "a Hide applied & closed quick pick, off unless you turn it on")
ok('j.closed ? " · 🔒 closed"' in html, "a closed job's card says so")
ok("jh-filters-v2" in flt, "your filters are remembered")
ok(all("filtered(" in html.split(f"function {fn}()")[1][:4000] for fn in ("renderNew", "renderFind")),
   "New jobs and Find jobs use the same filters")
js = "\n".join(re.findall(r"<script>(.*?)</script>", html, re.S))
p = Path(os.environ.get("TMPDIR", "/tmp")) / "jh-browse-check.js"
p.write_text(js)
ok(subprocess.run(["node", "--check", str(p)], capture_output=True).returncode == 0, "the page's script parses")
