import os
JH = os.environ.get("JH_TEST_DIR", os.getcwd())
os.chdir(JH)
import sys, subprocess, signal, time
sys.path.insert(0, JH)
from pathlib import Path
import auto_apply as AA
from playwright.sync_api import sync_playwright
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)

# a stand-in for `python apply.py` left open in a Terminal window, holding the application browser
Path("holder").mkdir(exist_ok=True)
Path("holder/apply.py").write_text("""import sys, time
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    ctx = p.chromium.launch_persistent_context(sys.argv[1], headless=True, channel="chromium")  # full browser: locks the profile like a visible one
    print("ready", flush=True)
    time.sleep(120)
""")

def hold():
    h = subprocess.Popen([sys.executable, "holder/apply.py", str(AA.PROFILE)], stdout=subprocess.PIPE, text=True)
    ok(h.stdout.readline().strip() == "ready", "another session opened the application browser")
    return h

h = hold()
with sync_playwright() as p:
    try:
        AA.open_browser(p, headless=True, channel="chromium").close()
        ok(False, "a session that's still running: explained, not taken over")
    except AA.BrowserBusy as e:
        ok("Ctrl+C" in str(e), "a session that's still running: explained, not taken over")
h.terminate(); h.wait(10)

h = hold()
h.send_signal(signal.SIGKILL); h.wait(10)  # that session crashed
time.sleep(1)
with sync_playwright() as p:
    try:
        ctx = AA.open_browser(p, headless=True, channel="chromium")
        ok(True, "after a session crashed, the browser opens anyway")
        ctx.close()
    except Exception as e:
        ok(False, f"after a session crashed, the browser opens anyway ({e})")

# a visible window: the page follows the window, so a laptop screen can scroll down to Submit; hidden: a fixed page
import auto_apply as AA2
seen_kw = AA2.window(False)
ok(seen_kw.get("no_viewport") is True and "viewport" not in seen_kw, "visible browser: no fixed page size, it follows the window")
ok(AA2.window(True) == {"viewport": {"width": 1200, "height": 900}}, "hidden browser: a fixed 1200x900 page for steady screenshots")
