import os
JH = os.environ.get("JH_TEST_DIR", os.getcwd())
os.chdir(JH)
import inspect, json, sys, tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
sys.path.insert(0, JH)
CO = Path(tempfile.mkdtemp(prefix="career-ops-"))
os.environ["JH_CAREEROPS_ROOT"] = str(CO)
import careerops, fetch_jobs, shortlist, webapp
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)
ago = lambda h: (datetime.now(timezone.utc) - timedelta(hours=h)).isoformat()

t = fetch_jobs.strip_html("<p>Intro line.</p><h3>About You:</h3><ul><li>Python</li><li>SQL &amp; Excel</li></ul><p>Pay: $18/hr</p>")
ok(t == "Intro line.\n\nAbout You:\n\n• Python\n• SQL & Excel\n\nPay: $18/hr", f"posting text keeps its headings and bullets ({t!r})")
ok("\n\n\n" not in fetch_jobs.strip_html("<p>a</p><p></p><p></p><p>b</p>"), "never more than one blank line in a row")
ok(len(fetch_jobs.job("Lever", "A", "Intern", "Seattle", "https://x.example/1", description="x" * 20000)["description"]) == 15000,
   "long postings are kept up to 15,000 characters")


def entry(i, title, company, hours, fit, **kw):
    return {"id": i * 40, "title": title, "company": company, "location": "Chicago, IL", "url": f"https://jobs.example.com/{i}",
            "posted": ago(hours), "first_seen": ago(hours), "fit": fit, "score": int((fit or 0) * 10), "source": "Lever",
            "description": "Intern, Analytics\n\nAbout You:\n• Excel\n\nPay Rate: $18.00 USD/hr. This is a full-time role. CPT students welcome.", **kw}


pool = {e["id"]: e for e in [
    entry("a", "Analytics Intern", "Zeno", 2, 8.2),
    entry("b", "Data Intern", "Beta", 5, 9.1),
    entry("c", "ML Intern", "Gamma", 7, 9.5),
    entry("d", "Software Engineer Intern", "Delta", 1, 7.0, description="Must be a U.S. citizen."),
    entry("e", "Cloud Co-op", "Epsilon", 1, None),
    entry("f", "AI Intern", "Zeta", 30, 8.8, posted_day_only=True, first_seen=ago(3)),
    entry("g", "Old Saved Intern", "Eta", 24 * 40, 6.0, saved="2026-12-01T10:00-08:00"),
]}
shortlist.save(pool)

n = webapp.new_jobs()
names = [j["company"] for j in n["jobs"]]
ok(names == ["Beta", "Zeta", "Zeno", "Delta", "Epsilon"], f"New jobs: every job from the last 6 hours, best match first ({names})")
ok(n["unrated"] == 1 and n["hours"] == 6, "jobs still being rated are counted")
z = next(j for j in n["jobs"] if j["company"] == "Zeta")
ok(z["found_how"] == "found", "a posting day without a time counts from when it was first found")
left = (datetime.fromisoformat(next(j for j in n["jobs"] if j["company"] == "Zeno")["leaves_at"]) - datetime.now(timezone.utc)).total_seconds() / 3600
ok(3.9 < left < 4.1, f"a job posted 2 hours ago has about 4 hours left in New jobs ({left:.2f})")
ok(not any(j["company"] == "Gamma" for j in n["jobs"]), "older than 6 hours: not in New jobs")

d = webapp.job_detail("a" * 40, read=False)
ok(d["glance"] == {"Level": "Internship", "Type": "Full-time", "Workplace": "On-site", "Field": "Data Science / Analytics",
                   "Pay": "Paid ($18.00 USD/hr)"}, f"details: at a glance ({d['glance']})")
ok(d["facts"]["sponsorship"] == "CPT/OPT students welcome" and "citizens_only" not in d["facts"], "details: work authorization")
ok("About You:\n• Excel" in d["description"], "details: the whole posting, with its shape")
ok(webapp.job_detail("nope") is None, "details of a job that's gone: nothing")

ok(webapp.save_job("b" * 40), "Save a job")
s = webapp.saved_jobs()["jobs"]
ok([j["company"] for j in s] == ["Beta", "Eta"] or [j["company"] for j in s] == ["Eta", "Beta"], f"Saved: every saved job ({[j['company'] for j in s]})")
ok(any(j["company"] == "Eta" for j in s) and any(j["company"] == "Eta" for j in webapp.jobs_feed()["jobs"]),
   "an old job stays in Saved and in Browse jobs (nothing is dropped for its age)")
webapp.save_job("b" * 40, False)
ok(not any(j["company"] == "Beta" for j in webapp.saved_jobs()["jobs"]), "unsave: it leaves Saved")

ok(careerops.h1b("Zeno")["status"] == "off", "H-1B history: off when career-ops isn't installed")
(CO / "scan.mjs").write_text("")
(CO / "plugins" / "h1b-sponsor").mkdir(parents=True)
(CO / "plugins" / "h1b-sponsor" / "check.mjs").write_text("")
h = careerops.h1b("Zeno")
ok(h["status"] == "off" and "isn't downloaded" in h["why"], f"H-1B history: says the data isn't downloaded yet ({h['why'][:60]})")

ok(careerops.hourly({"sources": {}}) is None, "the hourly career-ops search is off without [sources.careerops]")
c = {"sources": {"careerops": {"enabled": True, "root": str(CO), "everywhere_every_hours": 24}}}
first = careerops.hourly(c)
second = careerops.hourly(c)
ok(first["everywhere"] and not second["everywhere"], "every company once a day; the company list every hour")
ok(careerops.hourly({"sources": {"careerops": {"enabled": True, "hourly": False}}}) is None, "hourly = false turns it off")

import watch, shortlist as SL
ok("careerops.hourly(c)" in inspect.getsource(watch.check) and "careerops" in fetch_jobs.FAST_SOURCES,
   "the hourly new-job check searches career-ops, then reads what it found")
ok("def install_search" in inspect.getsource(SL) and "APPLY_AGENT" not in inspect.getsource(SL.install_search),
   "the daily search can be scheduled alone, with no apply times")
ok("if installed():" in inspect.getsource(SL.refresh), "search only: no resumes prepared for apply times that aren't on")

import dashboard
src = inspect.getsource(dashboard.H.app_get)
ok(all(r in src for r in ('"/api/app/job"', '"/api/app/saved"', '"/api/app/new"', '"/api/app/h1b"')), "the dashboard serves details, Saved, New jobs, H-1B")
html = Path("app.html").read_text()
ok(all(x in html for x in ('data-route="new"', 'data-view="new"', 'data-route="saved"', 'data-view="saved"', "function postingHTML",
                           "const leftText", "/api/app/job?id=", "<b>CPT / OPT</b>")), "the page has New jobs, Saved and the full details panel")
ok("/api/app/h1b" not in html and "H-1B history" not in html, "job details show CPT / OPT, not H-1B history")
route = html.split("function route()")[1][:400]
ok('"new"' in route and '"saved"' in route, "New jobs and Saved are routes")

n3 = webapp.new_jobs(3)
ok([j["company"] for j in n3["jobs"]] == ["Zeno", "Delta", "Epsilon"] and n3["hours"] == 3, f"the slider: posted in the last 3 hours ({[j['company'] for j in n3['jobs']]})")
ok(webapp.new_jobs(99)["hours"] == 24 and webapp.new_jobs(0.2)["hours"] == 1, "the slider stays between 1 and 24 hours")
ok("Gamma" in [j["company"] for j in webapp.new_jobs(24)["jobs"]], "24 hours shows the older ones too")

import progress, json as _j
progress.start_run("dashboard: Apply to your jobs")
progress.stage("tailor", "running")
progress.current(job="Intern, Analytics @ Zeno", step="Writing the cover letter", n=1, of=2)
progress.event("tailor", "Started 1 of 2: Intern, Analytics @ Zeno")
webapp.enqueue([{"url": "https://jobs.example.com/q", "title": "Data Intern", "company": "Beta"}])
a = webapp.applying()
ok(a["active"] and a["stage"] == "tailor" and a["current"]["job"] == "Intern, Analytics @ Zeno" and a["current"]["n"] == 1,
   "Currently applying: the stage, the job and how far through")
ok(a["queue"] and a["queue"][0]["company"] == "Beta", "Currently applying: what's waiting in the apply queue")
ok(a["recent"] and a["recent"][-1]["msg"].startswith("Started 1 of 2"), "Currently applying: the latest steps of this run")
progress.end_run("ok")
ok(not webapp.applying()["active"], "after the run: not active")
html2 = Path("app.html").read_text()
ok('id="applyingNow"' in html2 and html2.index('id="applyingNow"') < html2.index("✨ Top job matches"), "the panel sits above Top job matches")
ok("poll(refreshApplying, 4000)" in html2 and "refreshApplying();" in html2.split("async function applyNow")[1][:600], "it refreshes while the Dashboard is open, and right after an Apply tap")
ok('type="range" id="newHrs" min="1" max="24"' in html2 and "/api/app/new?hours=" in html2, "New jobs has a 1 to 24 hour slider")
import dashboard as _d
ok('"/api/app/applying"' in inspect.getsource(_d.H.app_get), "the dashboard serves Currently applying")
