import os
JH = os.environ.get("JH_TEST_DIR", os.getcwd())
os.chdir(JH)
import json, struct, sys, time, zlib
from datetime import date, timedelta
from pathlib import Path
sys.path.insert(0, JH)
import housekeeping as H
import ledger
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)

# a job site that goes quiet
H.HEALTH.unlink(missing_ok=True)
d0 = date(2026, 10, 1)
r = [H.source_check({"remoteok": a, "greenhouse": 50}, d0 + timedelta(days=i)) for i, a in enumerate([0, 0, 0, 0])]
ok(r == [[], [], ["remoteok"], []], f"no jobs 3 days in a row: one alert, not one every day after ({r})")
ok(H.quiet_sites() == ["remoteok"], "the dashboard sees it as quiet")
H.source_check({"remoteok": 12, "greenhouse": 50}, d0 + timedelta(days=4))
ok(H.quiet_sites() == [], "jobs again: no longer quiet")
ok(H.source_check({"remoteok": 0}, d0 + timedelta(days=5)) == [], "one quiet day after that isn't an alert")
h = json.loads(H.HEALTH.read_text())
ok(len(h["days"]) <= 14, "two weeks of history kept")

# Claude limits: one alert, then quiet for 6 hours; other errors never alert
H.STATE.unlink(missing_ok=True)
ok(H.claude_problem("Claude AI usage limit reached|1761300000"), "a usage limit: alert")
ok(not H.claude_problem("Claude API error 429: rate limit"), "...not again within 6 hours")
st = json.loads(H.STATE.read_text()); st["claude_alert"] = "2020-01-01T00:00:00"; H.STATE.write_text(json.dumps(st))
ok(H.claude_problem("Claude API error 429: too many requests"), "...again after 6 hours")
ok(not H.claude_problem("couldn't parse the reply"), "an error that isn't a limit: no alert")
st = json.loads(H.STATE.read_text()); st["claude_alert"] = "2020-01-01T00:00:00"; H.STATE.write_text(json.dumps(st))
ok(H.claude_problem("Claude Code didn't answer: Failed to authenticate: OAuth session expired and could not be refreshed"),
   "Claude Code signed out: alert (nothing gets rated or tailored until you sign in)")
ok(H.signed_out("Not logged in. Please run /login") and not H.signed_out("usage limit reached"), "signed out is told apart from a limit")


# old full-page screenshots become JPEGs; the record's link follows
def png(path, w=64, h=64):
    rows = b"".join(b"\x00" + b"".join(bytes([(x * 4) % 256, (y * 4) % 256, 128]) for x in range(w)) for y in range(h))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


old, new = Path("applications/old_1"), Path("applications/new_1")
for f in (old, new):
    f.mkdir(parents=True, exist_ok=True)
    png(f / "after_submit.png"); png(f / "before_submit.png")
png(old / "logo.png")
ago = time.time() - 40 * 86400
for p in [old / "after_submit.png", old / "before_submit.png", old / "logo.png"]:
    os.utime(p, (ago, ago))
ledger.LEDGER.unlink(missing_ok=True)
ledger.record(old, {"company": "Old", "title": "Intern", "url": "https://x/old"}, {})
ok(ledger.load()[0]["confirmation"] == "applications/old_1/after_submit.png", "the record links the screenshot")
n, saved = H.shrink()
ok(n == 2 and (old / "after_submit.jpg").exists() and not (old / "after_submit.png").exists(), f"old full-page screenshots became JPEGs ({n})")
ok((new / "after_submit.png").exists() and (old / "logo.png").exists(), "recent ones, and other pictures, are left alone")
ok(ledger.load()[0]["confirmation"] == "applications/old_1/after_submit.jpg", "the record's link follows")
ok(H.shot(old, "after_submit") == "after_submit.jpg" and H.shot(new, "after_submit") == "after_submit.png" and H.shot(old, "error") == "",
   "the dashboard finds a screenshot either way")
ok(abs((old / "after_submit.jpg").stat().st_mtime - ago) < 5, "the JPEG keeps the date the picture was taken")

# daily backups, 30 days kept
Path("answers.toml").exists() or Path("answers.toml").write_text("[personal]\n")
for i in range(35):
    (H.BACKUPS / (date(2026, 1, 1) + timedelta(days=i)).isoformat()).mkdir(parents=True, exist_ok=True)
copied = H.backup(date(2026, 10, 24))
ok("applied.json" in copied and "answers.toml" in copied and (H.BACKUPS / "2026-10-24" / "applied.json").exists(),
   "today's record and answers file are backed up")
ok(len([d for d in H.BACKUPS.iterdir() if d.is_dir()]) == 30, "the last 30 days are kept")
ok(oct((H.BACKUPS / "2026-10-24" / "answers.toml").stat().st_mode)[-3:] == "600", "the backed-up answers file is private")

# once a day
H.STATE.unlink(missing_ok=True)
ok(H.daily() is not None and H.daily() is None, "housekeeping runs once a day")
