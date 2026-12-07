import os
JH = os.environ.get("JH_TEST_DIR", os.getcwd())
os.chdir(JH)
import sys, json, threading, time
sys.path.insert(0, JH)
from datetime import datetime
from pathlib import Path
import auto_apply as AA
import morning_report as MR
from playwright.sync_api import sync_playwright
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)

# codes people paste
ok(AA.clean_code(" ab12-cd 34 ") == "ab12cd34", "spaces and dashes removed from a pasted code")
ok(AA.clean_code("12") is None and AA.clean_code("<script>") is None, "too short or odd characters rejected")

# messages
ok(AA.run_message(15, 20, 3, 2) == "Applied to 15 of 20. 3 are waiting for the code from your email: "
   "tap Finish on the dashboard. 2 need you.", "end-of-run text: applied, waiting for code, need you")
ok(AA.run_message(1, 1, 0, 0) == "Applied to 1 of 1.", "end-of-run text without extras")
sub = [{"title": "SWE Intern", "company": "Figma", "resume": "Alex_Figma.pdf", "when": datetime.now(), "check": ""}]
txt = MR.phone_text(sub, [{"folder": "x"}], [{"folder": "x"}], "/files/reports/morning/r.html")
ok("1. SWE Intern, Figma" in txt and "Resume: Alex_Figma.pdf" in txt and "1 waiting for the code" in txt,
   "morning text lists each application with its resume")

class FakeLive:
    def snap(self, *a, **k): pass

BOXES = """<p>Enter the 8-character security code we sent to your email</p>
<div>""" + "".join(f"<input maxlength=1 id=b{i}>" for i in range(8)) + """</div><button>Verify</button>"""

ONE = """<script>
function check(e) {
  e.preventDefault();
  document.body.innerHTML = document.getElementById('c').value === 'AB12CD34' ? '<h1>Thank you for applying!</h1>'
    : '<p>That security code is invalid. Enter the verification code we sent.</p>' + FORM;
}
const FORM = '<form onsubmit="check(event)"><label for=c>Security code</label><input id=c><button type=submit>Submit application</button></form>';
document.write("<p>We've sent a security code to your email.</p>" + FORM);
</script>"""

f = Path("applications/acme_intern_1"); f.mkdir(parents=True, exist_ok=True)
job = {"title": "SWE Intern", "company": "Acme"}

def feed(codes):
    """Like you typing codes on the dashboard: wait until it asks, then hand over each one."""
    for c in codes:
        for _ in range(200):
            if AA.CODE_WAIT.exists() and not AA.CODE_IN.exists():
                break
            time.sleep(0.1)
        time.sleep(0.3)
        AA.CODE_IN.write_text(json.dumps({"folder": f.name, **({"skip": True} if c is None else {"code": c})}))
        time.sleep(1.0)

with sync_playwright() as p:
    b = p.chromium.launch()
    page = b.new_page()
    page.set_default_timeout(3000)

    page.set_content(BOXES)
    ok(AA.type_code(page, "Q7X2M9KD"), "found the row of code boxes")
    ok("".join(page.input_value(f"#b{i}") for i in range(8)) == "Q7X2M9KD", "one character per box")

    page.set_content(ONE)
    t = threading.Thread(target=feed, args=(["WRONG123", "AB12CD34"],)); t.start()
    outcome, verify, problem = AA.wait_for_code(page, f, job, FakeLive(), minutes=2)
    t.join()
    ok(problem == "" and outcome.startswith("SUBMITTED"), f"wrong code, then the right one: submitted ({outcome!r} {problem!r})")
    ok(not AA.CODE_WAIT.exists() and not AA.CODE_IN.exists(), "nothing about the code is left on disk")

    page.set_content(ONE)
    t = threading.Thread(target=feed, args=([None],)); t.start()
    outcome, verify, problem = AA.wait_for_code(page, f, job, FakeLive(), minutes=2)
    t.join()
    ok(problem == "code" and not outcome, "Skip on the dashboard: not submitted")

    page.set_content("<p>Enter the security code we emailed you.</p><p>(no box to type it in)</p>")
    t = threading.Thread(target=feed, args=(["AB12CD34"],)); t.start()
    outcome, verify, problem = AA.wait_for_code(page, f, job, FakeLive(), minutes=2)
    t.join()
    ok(problem == "codebox", "no code box on the page: left for you")
    page.set_content("""<p>Enter the security code we emailed you.</p><input id=c>
      <script>setTimeout(() => document.body.innerHTML = '<h1>Thank you for applying!</h1>', 2500);</script>""")
    outcome, verify, problem = AA.wait_for_code(page, f, job, FakeLive(), minutes=1)
    ok(outcome == "SUBMITTED" and problem == "", "code typed in the browser window instead of the webpage: noticed, submitted")
    b.close()

# a code typed for a different application is ignored
AA.CODE_IN.write_text(json.dumps({"folder": "someone_else", "code": "AB12CD34"}))
ok(AA._read_code(f) is None, "a code for another application isn't used")

# a code is used exactly as in the email: lowercase letters stay lowercase, on the page and on a phone keyboard
ok(AA.clean_code(" ab-XY 1234 ") == "abXY1234", "a pasted code keeps its letters' case (spaces and dashes removed)")
html = open("app.html").read()
import re as _re
code_css = _re.findall(r"\.codein\{[^}]*\}", html.replace(" ", ""))
ok(code_css and all("uppercase" not in c for c in code_css) and 'autocapitalize="characters"' not in html,
   "the code boxes don't show or type capitals")
code_tags = _re.findall(r'<input[^>]*one-time-code[^>]*>', html)
ok(len(code_tags) >= 2 and all('autocapitalize="off"' in tag for tag in code_tags), "both code boxes turn phone auto-capitals off")

# Stop on the dashboard: the run is recorded as stopped, not as an error
import progress
progress.start_run("test")
progress.end_run("stopped")
ok(progress.load().get("status") == "stopped" and "Run stopped" in open("data/activity.jsonl").read().splitlines()[-1],
   "a stopped run says 'Run stopped', not 'Run ended with an error'")

# ...and the dashboard doesn't first call it a crash: the run it started (and is waiting for) is ended by its watcher
import subprocess
import dashboard
proc = subprocess.Popen(["true"]); proc.wait()
progress.start_run("test", pid=proc.pid)
dashboard.state["proc"] = proc
dashboard.check_run()
ok(progress.load().get("status") == "running" and "crashed" not in open("data/activity.jsonl").read().splitlines()[-1],
   "Stop pressed: the dashboard's own run isn't reported as crashed")
dashboard.state["proc"] = None
dashboard.check_run()
ok(progress.load().get("status") == "error" and any("crashed" in l for l in open("data/activity.jsonl").read().splitlines()[-3:]),
   "a run whose process vanished without the dashboard is still reported")

# just before applying, your rules are checked once more against the whole posting the resume skill read
import inspect
src = inspect.getsource(AA.run)
ok('jd.txt' in src and ("screen(" in src or "else screen)(" in src), "the apply step re-screens the full posting (jd.txt)")
