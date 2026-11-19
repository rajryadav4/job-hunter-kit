import os
JH = os.environ.get("JH_TEST_DIR", os.getcwd())
os.chdir(JH)
import sys, json
sys.path.insert(0, JH)
from datetime import datetime, timezone
from pathlib import Path
import auto_apply as AA
import apply as A
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)

FORM = """<form onsubmit="event.preventDefault(); document.body.innerHTML = '<h1>Thank you for applying!</h1>'">
<label for=fn>First Name</label><input id=fn name=first_name><label for=em>Email</label><input id=em name=email>
<button type=submit>Submit application</button></form>"""


def job(name):
    f = Path("applications", f"retry_{name}"); f.mkdir(parents=True, exist_ok=True)
    (f / "form.html").write_text(FORM)
    (f / "r.pdf").write_bytes(b"%PDF-1.4\n")
    (f / "job.json").write_text(json.dumps({"title": f"Intern {name}", "company": f"Co{name}", "url": f"https://x.com/{name}",
        "apply_url": (f / "form.html").resolve().as_uri(), "posted": datetime.now(timezone.utc).isoformat(), "source": "Greenhouse"}))
    (f / "manifest.json").write_text(json.dumps({"ats_after": 80, "eligibility": "ok", "resume_pdf": "r.pdf", "fit": 7}))
    return f


real_fill = A.fill_frame


def breaks(times):
    """fill_frame that fails the first `times` calls the way a closed tab does in Playwright."""
    calls = {"n": 0}
    def fill(*a, **k):
        calls["n"] += 1
        if calls["n"] <= times:
            raise RuntimeError("Page.fill: Target page, context or browser has been closed")
        return real_fill(*a, **k)
    return fill


# a tap or a closed tab breaks the first try: it starts again in a new tab and is sent in the same run
f = job("once")
A.fill_frame = breaks(1)
try:
    AA.run(only=[f])
finally:
    A.fill_frame = real_fill
ok((f / "submitted.flag").exists(), "broke while filling, nothing sent yet: started again in a new tab and sent in the same run")
ok(not (f / "apply_errors.txt").exists() and not (f / "needs_you.flag").exists(), "...not counted as a failed try, not left in Needs you")

# it keeps breaking: one retry only, then it's counted and waits for the next run as before
f = job("always")
A.fill_frame = breaks(99)
try:
    AA.run(only=[f])
finally:
    A.fill_frame = real_fill
errs = (f / "apply_errors.txt").read_text().strip() if (f / "apply_errors.txt").exists() else ""
ok(not (f / "submitted.flag").exists() and errs == "1", f"keeps breaking: tried twice in this run, then counted once ({errs or 'none'})")
