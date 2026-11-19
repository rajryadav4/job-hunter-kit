import os
JH = os.environ.get("JH_TEST_DIR", os.getcwd())
os.chdir(JH)
import sys, json, threading, time
sys.path.insert(0, JH)
from pathlib import Path
import auto_apply as AA
from playwright.sync_api import sync_playwright
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)

class FakeLive:
    def snap(self, *a, **k): pass

CODE_PAGE = """<script>
function check(e) { e.preventDefault();
  document.body.innerHTML = document.getElementById('c').value === 'AB12CD34' ? '<h1>Thank you for applying!</h1>' : '<p>Invalid security code.</p>'; }
document.write('<p>Enter the security code we emailed you.</p><form onsubmit="check(event)"><label for=c>Security code</label><input id=c><button type=submit>Submit</button></form>');
</script>"""
sent = []
def record_sent(pg, f, j, log, confirmed=None):
    sent.append((f.name, confirmed))

def act(payload, delay):
    time.sleep(delay)
    AA.PARKED_IN.write_text(json.dumps(payload))

with sync_playwright() as p:
    b = p.chromium.launch(); ctx = b.new_context()
    a, c = ctx.new_page(), ctx.new_page()
    a.set_content(CODE_PAGE)
    c.set_content("<p>Please solve the CAPTCHA</p><script>setTimeout(() => document.body.innerHTML = '<h1>Thanks for applying</h1>', 9000)</script>")
    for n in ("job_a", "job_c"):
        Path("applications", n).mkdir(parents=True, exist_ok=True)
    parked = {"job_a": {"folder": "job_a", "job": "A", "why": "code", "code": True, "note": "", "seen_ok_before": False, "page": a, "j": {}, "log": None},
              "job_c": {"folder": "job_c", "job": "C", "why": "captcha", "code": False, "note": "", "seen_ok_before": False, "page": c, "j": {}, "log": None}}
    threading.Thread(target=act, args=({"folder": "job_a", "action": "code", "code": "AB12CD34"}, 2)).start()
    t0 = time.time()
    AA.wait_parked(parked, FakeLive(), hours=0.02, record_sent=record_sent)
    names = dict(sent)
    ok("job_a" in names, "parked job: the code typed on the dashboard goes into its open page and it's sent")
    ok("job_c" in names and names["job_c"], "parked job finished by you in its window: noticed from the confirmation")
    ok(not parked and not AA.PARKED.exists(), "nothing left waiting once both are done")

    d = ctx.new_page(); d.set_content("<p>Which visa do you hold?</p>")
    Path("applications/job_d").mkdir(exist_ok=True)
    parked = {"job_d": {"folder": "job_d", "job": "D", "why": "question", "code": False, "note": "", "seen_ok_before": False, "page": d, "j": {}, "log": None}}
    threading.Thread(target=act, args=({"action": "close"}, 1.5)).start()
    t0 = time.time(); sent.clear()
    AA.wait_parked(parked, FakeLive(), hours=0.05, record_sent=record_sent)
    ok(time.time() - t0 < 15 and not sent, "Close them all: stops waiting, nothing recorded as sent")
    b.close()

# a whole run: job 1 hits a CAPTCHA after Submit and stays open where it stopped; job 2 is still applied to
from datetime import datetime, timezone
FORM = """<form onsubmit="event.preventDefault(); document.body.innerHTML = '%s'">
<label for=fn>First Name</label><input id=fn name=first_name><label for=em>Email</label><input id=em name=email>
<button type=submit>Submit application</button></form>"""
pages = {"cap": FORM % "<p>Please verify you are human to continue.</p>", "ok": FORM % "<h1>Thank you for applying!</h1>"}
folders = []
for name, html in pages.items():
    f = Path("applications", f"run_{name}"); f.mkdir(parents=True, exist_ok=True)
    (f / "form.html").write_text(html)
    (f / "r.pdf").write_bytes(b"%PDF-1.4\n")
    (f / "job.json").write_text(json.dumps({"title": f"Intern {name}", "company": f"Co{name}", "url": f"https://x.com/{name}",
        "apply_url": (f / "form.html").resolve().as_uri(), "posted": datetime.now(timezone.utc).isoformat(), "source": "Greenhouse"}))
    (f / "manifest.json").write_text(json.dumps({"ats_after": 80, "eligibility": "ok", "resume_pdf": "r.pdf", "fit": 7}))
    folders.append(f)
def skip_when_parked():
    for _ in range(300):
        try:
            if any(x["folder"] == "run_cap" for x in json.loads(AA.PARKED.read_text())) and \
                    Path("applications/run_ok/submitted.flag").exists():
                break
        except Exception:
            pass
        time.sleep(0.2)
    seen["parked_while_waiting"] = (Path("applications/run_ok/submitted.flag").exists(), json.loads(AA.PARKED.read_text()))
    AA.PARKED_IN.write_text(json.dumps({"folder": "run_cap", "action": "skip"}))
seen = {}
t = threading.Thread(target=skip_when_parked); t.start()
AA.run(only=folders)
t.join()
ok_sent, waiting = seen["parked_while_waiting"]
ok(ok_sent, "the next job was applied to while the stuck one waited")
ok([x["folder"] for x in waiting] == ["run_cap"] and "CAPTCHA" in waiting[0]["why"], "the stuck job stayed open where it stopped (CAPTCHA)")
ok((Path("applications/run_cap") / "skipped.flag").exists() and not (Path("applications/run_cap") / "submitted.flag").exists(),
   "Skip on the dashboard: closed, not sent")

# watch mode: you close the browser window, then tap I submitted it myself / Submit it for me on the dashboard
real_wait = AA.wait_for_you
def closed_then(action):
    def fake(page, f, j, why, live, minutes=30, kind="help"):
        for pg in list(page.context.pages):
            pg.close()
        return action
    return fake
for name, action in (("closed_sent", "submitted"), ("closed_go", "go")):
    f = Path("applications", f"run_{name}"); f.mkdir(parents=True, exist_ok=True)
    (f / "form.html").write_text(pages["ok"])
    (f / "r.pdf").write_bytes(b"%PDF-1.4\n")
    (f / "job.json").write_text(json.dumps({"title": f"Intern {name}", "company": f"Co{name}", "url": f"https://x.com/{name}",
        "apply_url": (f / "form.html").resolve().as_uri(), "posted": datetime.now(timezone.utc).isoformat(), "source": "Greenhouse"}))
    (f / "manifest.json").write_text(json.dumps({"ats_after": 80, "eligibility": "ok", "resume_pdf": "r.pdf", "fit": 7}))
    AA.wait_for_you = closed_then(action)
    try:
        AA.run(only=[f], watch=True)
    finally:
        AA.wait_for_you = real_wait
sent_f, go_f = Path("applications/run_closed_sent"), Path("applications/run_closed_go")
by = (sent_f / "submitted_by.txt").read_text().strip() if (sent_f / "submitted_by.txt").exists() else ""
ok((sent_f / "submitted.flag").exists() and by == "you", "window closed, then I submitted it myself: recorded as sent by you (no crash)")
import ledger
e = ledger.has_applied("Coclosed_sent", "Intern closed_sent", "https://x.com/closed_sent")
ok(e is not None and not e.get("confirmed") and "window was closed" in (e.get("note") or ""), "...marked to check, since no confirmation could be seen")
ok(not (go_f / "submitted.flag").exists() and "closed" in ((go_f / "needs_you.flag").read_text() if (go_f / "needs_you.flag").exists() else ""),
   "window closed, then Submit it for me: left in Needs you, not sent and no crash")

# a job behind a short link that leads to Workday is skipped before the browser opens it
import fetch_jobs
f = Path("applications/run_shortlink"); f.mkdir(parents=True, exist_ok=True)
(f / "r.pdf").write_bytes(b"%PDF-1.4\n")
(f / "jd.txt").write_text("Software Engineer Intern. Python. CPT welcome.")
(f / "job.json").write_text(json.dumps({"title": "Intern shortlink", "company": "Coshort", "url": "https://go.vansh.nyc/e3",
    "apply_url": "https://go.vansh.nyc/e3", "posted": datetime.now(timezone.utc).isoformat(), "source": "GitHub vanshb03"}))
(f / "manifest.json").write_text(json.dumps({"ats_after": 80, "eligibility": "ok", "resume_pdf": "r.pdf", "fit": 7}))
real_final = fetch_jobs.final_page
fetch_jobs.final_page = lambda url: ("https://cisco.wd5.myworkdayjobs.com/Cisco_Careers/job/X", "") if "go.vansh.nyc" in url else ("", "")
try:
    AA.run(only=[f])
finally:
    fetch_jobs.final_page = real_final
flag = (f / "skipped.flag").read_text() if (f / "skipped.flag").exists() else ""
ok("account required" in flag and "myworkdayjobs" in flag and not (f / "submitted.flag").exists(),
   f"a short link that leads to Workday is skipped before applying ({flag[:70]})")
(f / "skipped.flag").unlink()
fetch_jobs.final_page = lambda url: (("https://careers.qualcomm.com/careers/job/446720740529", '<link href="https://static.eightfold.ai/x.css">')
                                     if "go.vansh.nyc" in url else ("", ""))
try:
    AA.run(only=[f])
finally:
    fetch_jobs.final_page = real_final
flag = (f / "skipped.flag").read_text() if (f / "skipped.flag").exists() else ""
ok("Eightfold career site" in flag and not (f / "submitted.flag").exists(),
   f"one tailored earlier whose link leads to an Eightfold career site is skipped before applying ({flag[:90]})")
