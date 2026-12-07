import os
JH = os.environ.get("JH_TEST_DIR", os.getcwd())
os.chdir(JH)
import json, sys, threading, time, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
sys.path.insert(0, JH)
import ledger, shortlist, webapp
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)
iso = lambda d: (datetime.now(timezone.utc) - timedelta(days=d)).isoformat()

# ---- the job feed: rated matches still open to you, best first, with what the cards show
pool = {
    "a" * 40: {"id": "a" * 40, "title": "Software Engineer Intern", "company": "Acme", "location": "Seattle, WA (Hybrid)",
               "url": "https://jobs.example.com/a", "posted": iso(1), "fit": 8.4, "score": 84, "source": "Greenhouse",
               "description": "Build APIs. Pay $40 - $45 /hr.", "matched": ["Python"]},
    "b" * 40: {"id": "b" * 40, "title": "Data Intern", "company": "Beta", "location": "Remote, US", "url": "https://jobs.example.com/b",
               "posted": iso(2), "fit": 6.1, "source": "Lever", "description": ""},
    "c" * 40: {"id": "c" * 40, "title": "Old Intern", "company": "Gamma", "location": "Boston, MA", "url": "https://jobs.example.com/c",
               "posted": iso(60), "fit": 9.0, "source": "Lever", "description": ""},
    "d" * 40: {"id": "d" * 40, "title": "Unrated Intern", "company": "Delta", "location": "Austin, TX", "url": "https://jobs.example.com/d",
               "posted": iso(1), "fit": None, "source": "Lever", "description": ""},
}
shortlist.save(pool)
f = webapp.jobs_feed()
titles = [j["title"] for j in f["jobs"]]
ok(titles == ["Old Intern", "Software Engineer Intern", "Data Intern", "Unrated Intern"],
   f"feed: every job, however old, best match first; nothing left out ({titles})")
ok([j["rated"] for j in f["jobs"]] == [True, True, True, False] and 15 <= f["jobs"][3]["score"] <= 85, "a job Claude hasn't rated yet shows an estimated match")
a, b = f["jobs"][1], f["jobs"][2]
ok(a["workplace"] == "Hybrid" and a["pay"].startswith("$40") and a["on_list"] and not b["on_list"]
   and b["workplace"] == "Remote", f"cards: workplace, pay and whether it's on the list ({a['workplace']}, {a['pay']})")
ok(webapp.save_job("a" * 40) and shortlist.load()["a" * 40].get("saved") and webapp.save_job("a" * 40, False)
   and not shortlist.load()["a" * 40].get("saved"), "Save and unsave a job")
ok(webapp.pass_job("b" * 40) and not any(j["company"] == "Beta" for j in webapp.jobs_feed()["jobs"]), "Pass: the job leaves the feed for good")
ok(not webapp.save_job("nope"), "an unknown job id changes nothing")

# ---- a job with a resume already made: its card carries the resume, cover letter and ATS for the details panel
import tailor
fa = tailor.APPS / "Acme_Software_Engineer_Intern_test"
fa.mkdir(parents=True, exist_ok=True)
(fa / "job.json").write_text(json.dumps(pool["a" * 40]))
(fa / "manifest.json").write_text(json.dumps({"resume_pdf": "Raj_Resume.pdf", "eligibility": "eligible"}))
(fa / "Raj_Resume.pdf").write_bytes(b"%PDF-1.4")
(fa / "Raj_Cover_Letter.pdf").write_bytes(b"%PDF-1.4")
(fa / "notes.md").write_text("Format: Jake's | ATS: 61% -> 84%\n")
d = webapp.job_detail("a" * 40, read=False)["docs"]
ok(d and d["folder"] == fa.name and d["pdf"].endswith("Raj_Resume.pdf") and d["cover"].endswith("Cover_Letter.pdf")
   and d["ats_after"] == 84 and not d["sent"], f"a job's card carries the resume made for it ({d and d['pdf']})")
ok(webapp.job_detail("d" * 40, read=False)["docs"] is None, "a job with no resume yet carries none")

# ---- an Apply that finds a job isn't open to you (undergrads only...): it leaves the feed and the top list
import import_jobs
shortlist.save({**shortlist.load(), "e" * 40: {"id": "e" * 40, "title": "AI Intern", "company": "Epsilon", "location": "Redmond, WA",
                "url": "https://jobs.example.com/e", "posted": iso(1), "fit": 8.2, "source": "Adzuna", "description": ""}})
ok(any(j["company"] == "Epsilon" for j in webapp.jobs_feed()["jobs"]), "a rated match shows before anyone applies")
job_e = {"title": "AI Intern", "company": "Epsilon", "url": "https://jobs.example.com/e"}
job_f = {"title": "AI Intern", "company": "Acme", "url": "https://jobs.example.com/a"}
head = import_jobs.write_result("1 link", 2, [], [(job_e, 'only for undergraduates ("Currently pursuing Bachelor\'s")'),
                                                 (job_f, "the page didn't load")], [], {}, False)
ep = [j for j in webapp.jobs_feed()["jobs"] if j["company"] == "Epsilon"]
ok("degree level" in head and ep and "undergraduates" in ep[0]["note"] and not any(e["company"] == "Epsilon" for e in shortlist.top()),
   "not open to your degree level: it stays in the feed with the reason, and leaves the apply list")

# ---- nothing leaves Browse jobs: applied and closed jobs stay, labelled, and never go to an apply run
shortlist.save({**shortlist.load(), "g" * 40: {"id": "g" * 40, "title": "Done Intern", "company": "Gee", "location": "Austin, TX",
                "url": "https://jobs.example.com/g", "posted": iso(1), "fit": 9.5, "source": "Lever", "description": "", "taken": True},
                "h" * 40: {"id": "h" * 40, "title": "Shut Intern", "company": "Aitch", "location": "Austin, TX",
                "url": "https://jobs.example.com/h", "posted": iso(1), "fit": 9.5, "source": "GitHub SimplifyJobs", "description": "",
                "closed": iso(4)}})
fj = {j["company"]: j for j in webapp.jobs_feed()["jobs"]}
ok(fj.get("Gee", {}).get("applied") and fj.get("Aitch", {}).get("closed"), "applied and closed jobs stay in the feed, labelled")
ok(not any(e["company"] in ("Gee", "Aitch") for e in shortlist.top()), "...and never go to an apply run")
ok(any(j["company"] == "Acme" for j in webapp.jobs_feed()["jobs"]), "a page that didn't load stays (it may work next time)")

# ---- tracker: add, move through stages, pipeline counts, CSV export
before = len(ledger.load())
webapp.add_application("Initech", "Backend Intern", "https://initech.example/jobs/1", "2026-11-20", "Interviewing")
e = ledger.has_applied("Initech", "Backend Intern", "")
ok(e and e["by"] == "manual" and e.get("response") == "interview" and e["applied_at"].startswith("2026-11-20"),
   "Add application: by you, with its date and stage")
try:
    webapp.add_application("Initech", "Backend Intern")
    ok(False, "the same application twice is refused")
except ValueError:
    ok(True, "the same application twice is refused")
p = webapp.pipeline(months=0)
stages = {s["key"]: len(s["cards"]) for s in p["stages"]}
ok(stages["interviewing"] >= 1 and p["total"] == len(ledger.load()), f"pipeline: every application, by stage ({stages})")
csv_text = webapp.export_tracker_csv()
ok(csv_text.startswith("Company Name,Job Title,Status") and "Initech" in csv_text and "Interviewing" in csv_text,
   "Export CSV: Tsenta's columns, stages kept")
added, skipped = webapp.import_tracker_csv(b"Company Name,Job Title,Status,Applied Date,Job URL,Notes,Job Description\n"
                                           b"Hooli,ML Intern,Offer,2026-11-25,https://hooli.example/1,,\n")
ok((added, skipped) == (1, 0) and ledger.has_applied("Hooli", "ML Intern", "").get("response") == "offer", "Import CSV from the page")

# ---- inbox: pasted emails are classified, matched to the application, and move its stage
m = webapp.paste_email("From: talent@initech.example\nSubject: Update on your Initech application\n\nHi Alex, unfortunately we have "
                       "decided to move forward with other candidates for the Backend Intern role at Initech.")
ok(m["category"] == "Rejection" and m["company"] == "Initech" and m["status_set"] == "rejected"
   and ledger.has_applied("Initech", "Backend Intern", "").get("response") == "rejected",
   f"a pasted rejection is filed under Initech and moves it to Rejected ({m['category']}, {m['company']})")
m2 = webapp.paste_email("From: recruiting@hooli.example\nSubject: Interview availability\n\nCould you share your availability for a "
                        "phone screen next week?", apply_status=False)
ok(m2["category"] == "Interview" and m2["status_set"] == "" and ledger.has_applied("Hooli", "ML Intern", "").get("response") == "offer",
   "with 'update the stage' off, the stage stays")
ok(len(webapp.inbox()) == 2 and webapp.delete_email(m2["id"]) and len(webapp.inbox()) == 1, "messages are kept, newest first, and can be deleted")
try:
    webapp.paste_email("hi")
    ok(False, "a too-short paste is refused")
except ValueError:
    ok(True, "a too-short paste is refused")
rej = next(s for s in webapp.pipeline(months=0)["stages"] if s["key"] == "rejected")
ok(any(c["company"] == "Initech" and c["emails"] == 1 for c in rej["cards"]), "pipeline cards count their filed emails")

# ---- networking: companies from your applications, public search links only
cos = webapp.companies()
ini = next(c for c in cos if c["company"] == "Initech")
ok(ini["applications"][0]["stage"] == "rejected" and set(ini["links"]) == {"LinkedIn", "People", "Alumni", "Careers", "News"}
   and all(v.startswith("https://") for v in ini["links"].values()), "networking: a company page with its applications and search links")
try:
    webapp.outreach("Initech")  # JH_NO_CLAUDE: no Claude, so a plain message instead of a call
    ok(False, "outreach without Claude says so")
except ValueError as err:
    ok("Claude" in str(err), "outreach without Claude says so")

# ---- resumes and the review diff
d = Path("applications/general_best_resume"); d.mkdir(parents=True, exist_ok=True)
t = Path("applications/acme_swe_intern_aaaa"); t.mkdir(parents=True, exist_ok=True)
(t / "manifest.json").write_text(json.dumps({"resume_pdf": "R.pdf"}))
(t / "job.json").write_text(json.dumps({"company": "Acme", "title": "Software Engineer Intern"}))
(t / "R.pdf").write_bytes(b"%PDF-1.4\n")
(t / "resume.txt").write_text("Alex Rivera\nBuilt Python APIs for Acme\n")
(t / "hold.flag").write_text("x")
r = webapp.resumes()
ok(any(x["folder"] == t.name and x["held"] for x in r["tailored"]), "tailored resumes are listed, with the ones waiting for your OK")
diff = webapp.resume_diff(t.name)
ok(any(x["op"] == "add" and "Acme" in x["text"] for x in diff["lines"]), "the review shows what tailoring added")
try:
    webapp.resume_diff("../etc")
    ok(False, "a folder outside applications/ is refused")
except ValueError:
    ok(True, "a folder outside applications/ is refused")

# ---- the apply queue: tap Apply as often as you like; batches go out in the background
webapp.unqueue()
ok(webapp.enqueue([{"url": "https://jobs.example.com/a", "title": "SWE Intern", "company": "Acme"},
                   {"url": "https://jobs.example.com/b"}, {"url": "not a link"}]) == (2, 2), "Apply adds jobs to the queue (bad links ignored)")
ok(webapp.enqueue([{"url": "https://jobs.example.com/a"}]) == (0, 2), "a job already waiting isn't queued twice")
webapp.enqueue([{"url": "https://jobs.example.com/p"}], practice=True)
batch, practice = webapp.take_batch()
ok([x["url"] for x in batch] == ["https://jobs.example.com/a", "https://jobs.example.com/b"] and not practice
   and [x["url"] for x in webapp.queue()] == ["https://jobs.example.com/p"], "a batch keeps practice and real applications apart")
webapp.unqueue("https://jobs.example.com/p")
ok(webapp.queue() == [], "Remove takes a job off the queue")

# ---- auto apply summary
s = webapp.auto_apply()
ok([l["name"] for l in s["lanes"]] == ["Top list", "New internships"] and s["per_day"] >= 1 and s["times"], "Auto Apply: two lanes, times and the cap")

# ---- the dashboard serves the new page and its data
os.environ["JH_PORT"] = "8798"
import importlib, dashboard
importlib.reload(dashboard)
srv = dashboard.ThreadingHTTPServer(("127.0.0.1", 8798), dashboard.H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
time.sleep(0.3)
page = urllib.request.urlopen("http://127.0.0.1:8798/").read().decode()
ok('data-route="jobs"' in page and "Browse jobs" in page and "Tracker" in page, "/ is the new main page")
ok('data-view="activity"' in urllib.request.urlopen("http://127.0.0.1:8798/classic").read().decode(), "/classic now opens the new page (Activity)")
feed = json.loads(urllib.request.urlopen("http://127.0.0.1:8798/api/app/jobs").read())
ok(any(j["company"] == "Acme" for j in feed["jobs"]), "/api/app/jobs answers")
req = urllib.request.Request("http://127.0.0.1:8798/api/app/jobs/save", data=json.dumps({"id": "a" * 40}).encode(),
                             headers={"Content-Type": "application/json"})
try:
    urllib.request.urlopen(req)
    ok(False, "a POST without the dashboard's header is refused")
except urllib.error.HTTPError as err:
    ok(err.code == 403, "a POST without the dashboard's header is refused (other websites can't act)")
csv_resp = urllib.request.urlopen("http://127.0.0.1:8798/api/app/tracker.csv")
ok("text/csv" in csv_resp.headers.get("Content-Type", "") and b"Company Name" in csv_resp.read(), "Export CSV downloads")
srv.shutdown()
