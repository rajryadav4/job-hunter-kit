import os
JH = os.environ.get("JH_TEST_DIR", os.getcwd())
os.chdir(JH)
import sys, time, threading, tomllib
from pathlib import Path
sys.path.insert(0, JH)
import fetch_jobs as F
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)
s = tomllib.loads(Path("config.toml").read_text())["search"]

# several at a time, results in order, one failure doesn't stop the rest
def slow(x):
    time.sleep(0.3)
    if x == 3:
        raise RuntimeError("boom")
    return x * 10
t = time.time()
res = F.run_each(slow, range(10))
took = time.time() - t
ok([r for _, r, e in res if e is None] == [0, 10, 20, 40, 50, 60, 70, 80, 90], "results come back in order")
ok(isinstance(res[3][2], RuntimeError), "a failing item is reported, the others still run")
ok(took < 1.5, f"10 slow calls run side by side ({took:.1f}s, not 3s)")
ok(len(F.run_each(slow, [1, 2], workers=1)) == 2, "workers=1 runs them one by one (Adzuna's rate limit)")

# company boards in parallel; a board that fails is counted, not fatal
F.BOARDS.clear(); F.BOARDS.update({a: {} for a in F.BOARD_PATTERNS})
F.DISCOVERY.clear(); F.DISCOVERY.update({"enabled": True, "max_boards_per_run": 60})
for t_ in ("good1", "good2", "bad"):
    F.BOARDS["greenhouse"][t_] = {"first_seen": "x", "last_checked": "", "fails": 0}
calls = []
lock = threading.Lock()


def fake(url):
    with lock:
        calls.append(url)
    time.sleep(0.2)
    if "/bad/" in url:
        raise RuntimeError("404")
    if url.endswith("/jobs"):
        return {"jobs": [{"id": 1, "title": "Software Engineer Intern", "absolute_url": url + "/1", "location": {"name": "Boston, MA"}}]}
    return {"content": "Python"}


F.get_json = fake
t = time.time()
got = F.src_greenhouse([], s)
ok(len(got) == 2 and F.BOARDS["greenhouse"]["bad"]["fails"] == 1, "boards searched together; the broken one is counted as a failure")
ok(time.time() - t < 1.0, "three boards (and their postings) in parallel")

# looking up one company's board never turns discovery off for the rest of the run
F._BOARD_JOBS.clear()
F._board_jobs("greenhouse", "good1", s)
ok(F.DISCOVERY["enabled"] is True and not getattr(F._LOCAL, "one_board", False), "a one-board lookup leaves discovery on")
calls.clear()
F._BOARD_JOBS.clear()
F._board_jobs("greenhouse", "good2", s)
ok(not any("/good1/" in u or "/bad/" in u for u in calls), "...and fetches only that board, not the discovered ones")
