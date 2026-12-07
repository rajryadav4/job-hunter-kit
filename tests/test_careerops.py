import os
JH = os.environ.get("JH_TEST_DIR", os.getcwd())
os.chdir(JH)
import hashlib, json, sys, tempfile, tomllib
from datetime import datetime, timedelta, timezone
from pathlib import Path
sys.path.insert(0, JH)

CO = Path(tempfile.mkdtemp(prefix="career-ops-"))
os.environ["JH_CAREEROPS_ROOT"] = str(CO)
import careerops, fetch_jobs, shortlist, webapp
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)
day = lambda d: (datetime.now(timezone.utc) - timedelta(days=d)).strftime("%Y-%m-%d")
sha = lambda u: hashlib.sha1(u.strip().lower().encode()).hexdigest()

r = careerops.parse_line("- [ ] https://jobs.example.com/1 | Acme | Software Engineer Intern | Seattle, WA | posted: 2026-12-01 | note: x")
ok(r == {"url": "https://jobs.example.com/1", "company": "Acme", "title": "Software Engineer Intern", "location": "Seattle, WA",
         "posted": "2026-12-01"}, f"a pipeline line: link, company, title, place and posting date ({r})")
r = careerops.parse_line("- [ ] https://jobs.example.com/2 | Beta | Data Intern | posted: 2026-12-02")
ok(r["location"] == "" and r["posted"] == "2026-12-02", "a line with a date but no place")
r = careerops.parse_line("- [ ] https://jobs.example.com/3 | Gamma | ML Intern | Boston, MA | $40/hr | trust: 1 flags")
ok(r["location"] == "Boston, MA" and r["posted"] is None, "pay and trust cells are not taken for the place")
ok(careerops.parse_line("- [x] https://jobs.example.com/4 | Done | Intern") is None, "a processed line is left out")
ok(careerops.parse_line("- [ ] local:jds/acme.md | Acme | Intern") is None, "a line without a web link is left out")
ok(careerops.parse_line("- [ ] https://jobs.example.com/5") is None, "a bare link without company and title is left out")
ok(careerops.parse_line("Paste job URLs below") is None, "text that isn't a job is left out")

ok(not careerops.installed(CO) and careerops.src({}, {}) == [], "not installed: the source gives nothing")
(CO / "scan.mjs").write_text("")
(CO / "data").mkdir()
lines = [
    f"- [ ] https://jobs.example.com/a | Acme | Software Engineer Intern | Seattle, WA | posted: {day(1)}",
    "- [ ] https://jobs.example.com/b | Beta | Data Engineer Intern | Austin, TX",
    f"- [ ] https://jobs.example.com/c | Gamma | Senior Software Engineer | Seattle, WA | posted: {day(1)}",
    f"- [ ] https://jobs.example.com/d | Delta | Machine Learning Intern | London, United Kingdom | posted: {day(1)}",
    f"- [ ] https://jobs.example.com/e | Epsilon | AI Intern | Remote, US | posted: {day(40)}",
    f"- [ ] https://jobs.example.com/f | Zeta | Backend Intern | New York, NY | posted: {day(1)}",
]
(CO / "data" / "pipeline.md").write_text("# Pipeline\n\n## Pending\n\n" + "\n".join(lines)
                                          + "\n\n## Processed\n\n- [ ] https://jobs.example.com/old | Old | Software Intern | Seattle, WA\n")
(CO / "data" / "scan-history.tsv").write_text("url\tfirst_seen\tportal\ttitle\tcompany\tstatus\n"
                                              f"https://jobs.example.com/b\t{day(2)}\tgreenhouse\tData Engineer Intern\tBeta\tadded\n")
p = careerops.pending(CO)
ok([x["company"] for x in p] == ["Acme", "Beta", "Gamma", "Delta", "Epsilon", "Zeta"], "only the Pending section is read")
ok(careerops.first_seen(CO) == {"https://jobs.example.com/b": day(2)}, "the day career-ops first saw a job, from its scan history")

shortlist.save({sha("https://jobs.example.com/f"): {"id": sha("https://jobs.example.com/f"), "title": "Backend Intern",
                                                    "company": "Zeta", "url": "https://jobs.example.com/f", "fit": 7.0}})
got = careerops.src({"root": str(CO)}, {})
ok(len(got) == 5 and all(j["source"] == "career-ops" for j in got), f"the source: every pending job not yet in your matches ({len(got)})")
b = next(j for j in got if j["company"] == "Beta")
ok(b["posted"] == f"{day(2)}T00:00:00+00:00", "no posting date: the day career-ops first saw it")
ok(next(j for j in got if j["company"] == "Acme")["posted"].startswith(day(1)), "a posting date from the line")
ok(not any(j["company"] == "Zeta" for j in got), "a job already in your matches isn't read again")

ok(any(k == "careerops" for k, _ in fetch_jobs.SOURCES), "career-ops is one of the job sources")
st = careerops.settings({"sources": {}})
ok(not st["enabled"] and st["root"] == CO, "no [sources.careerops]: off; JH_CAREEROPS_ROOT says where it is")
ok(careerops.settings(section={"enabled": False})["enabled"] is False and careerops.settings(section={"root": "x"})["enabled"],
   "enabled unless it says enabled = false")

c = tomllib.loads(Path("config.toml").read_text())
c["sources"]["careerops"] = {"enabled": True, "root": str(CO)}
new, skipped = fetch_jobs.main(c, pool=True, only={"careerops"})
names = sorted(j["company"] for j in new)
ok(names == ["Acme", "Beta"], f"only career-ops searched, with the usual checks: internships, U.S., young enough ({names})")
ok(not (Path("data") / "sources.json").exists() and not list(Path("reports").glob("jobs_*.md")),
   "a career-ops search leaves the full search's report and source counts alone")

res = careerops.search()
pool = shortlist.load()
mine = [e for e in pool.values() if e.get("source") == "career-ops"]
ok(res["added"] == 2 and sorted(e["company"] for e in mine) == ["Acme", "Beta"] and all(e["fit"] is None for e in mine),
   f"a search adds its internships to your matches, waiting for a rating ({res['added']})")
ok(any("tests" in e for e in res["errors"]), "tests never start a real search")
last = json.loads((Path("data") / "careerops.json").read_text())
ok(last["added"] == 2 and "summary" in last and len(last["found"]) == 2, "what the search found is kept for the Find jobs tab")
again = careerops.search()
ok(again["added"] == 0, "a second search adds nothing twice")

w = webapp.careerops()
ok(w["installed"] and w["pending"] == 6 and w["in_matches"] == 2 and w["unrated"] == 2 and w["last"]["added"] == 0,
   f"the Find jobs tab: installed, waiting in career-ops, in your matches, unrated ({w['pending']}, {w['in_matches']}, {w['unrated']})")

import dashboard
ok(dashboard.TASKS["careerops"][-2:] == ["careerops.py", "--search"] and "careerops" in dashboard.TASK_NAMES,
   "the dashboard can start a career-ops search")
html = Path("app.html").read_text()
ok('data-route="find"' in html and 'data-view="find"' in html and '"find"' in html.split("function route()")[1][:300]
   and "function renderFind" in html, "the Find jobs tab: link, screen and route")

ok(careerops.main(["--search", "--days", "x"]) == 2, "--days needs a number")
ok(careerops.main([]) == 2, "no command: shows how to use it")
os.environ.pop("JH_CAREEROPS_ROOT")
ok(careerops.settings(section={})["root"] == Path("~/career-ops").expanduser(), "default place: ~/career-ops")
