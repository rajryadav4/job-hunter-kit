#!/usr/bin/env python3
"""
Health checks and housekeeping, once a day (after the top list's refresh and the morning report).

  - Job sites: postings per site are kept for 14 days (data/source_health.json); a site that returns no jobs 3 days in
    a row sends one alert (it may have changed or be down) and is marked on the dashboard until it recovers.
  - Claude: when tailoring, rating or the helper hits your account's limit, one alert (at most every 6 hours).
  - Screenshots: full-page pictures older than 30 days are turned into JPEGs (much smaller); links to them follow.
  - Backups: your application record, learned answers, answers file and top list are copied to backups/daily/<date>/
    every day; the last 30 days are kept. backups/ is never committed.

  python housekeeping.py        run today's housekeeping now (it runs once a day on its own)
"""
import json
import os
import re
import shutil
import subprocess
from datetime import date, datetime, timedelta
from pathlib import Path

import notify
import progress

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
HEALTH = DATA / "source_health.json"
STATE = DATA / "housekeeping.json"
BACKUPS = ROOT / "backups" / "daily"
QUIET_DAYS = 3        # a site with no jobs this many days in a row gets an alert
SHRINK_AFTER = 30     # days before full-page screenshots become JPEGs
KEEP_BACKUPS = 30     # days of daily backups kept
BACKED_UP = ["data/applied.json", "data/learned_answers.json", "answers.toml", "data/pool.json", "data/claude_reviews.json"]
SHOTS = ("before_submit", "after_submit", "error")


def _load(p, default):
    try:
        return json.loads(p.read_text())
    except Exception:
        return default


def _save(p, d):
    p.parent.mkdir(exist_ok=True)
    tmp = p.with_name(p.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(d, indent=1))
    os.replace(tmp, p)


def shot(folder, base):
    """The file name of a screenshot in an application folder ("after_submit.png", or .jpg once it's been shrunk),
    or "" if there's none."""
    for ext in (".png", ".jpg"):
        if (Path(folder) / f"{base}{ext}").exists():
            return f"{base}{ext}"
    return ""


# ------------------------------------------------------------------------------------------------ job-site health

def source_check(counts, today=None):
    """Record today's postings per site. Returns the sites that have now had no jobs QUIET_DAYS days in a row (each is
    alerted once, until it returns jobs again)."""
    today = (today or date.today()).isoformat()
    h = _load(HEALTH, {"days": {}, "alerted": {}})
    day = h["days"].setdefault(today, {})
    for src, n in counts.items():
        day[src] = max(day.get(src, 0), int(n))  # several searches in a day: the best
    keep = sorted(h["days"])[-14:]
    h["days"] = {d: h["days"][d] for d in keep}
    quiet = []
    for src in counts:
        recent = [h["days"][d].get(src) for d in keep[-QUIET_DAYS:]]
        if len(recent) == QUIET_DAYS and all(n == 0 for n in recent):
            if src not in h["alerted"]:
                h["alerted"][src] = today
                quiet.append(src)
        elif counts[src] > 0:
            h["alerted"].pop(src, None)  # back to normal
    _save(HEALTH, h)
    for src in quiet:
        notify.send("Job site quiet", f"{src} returned no jobs {QUIET_DAYS} days in a row: it may have changed or be down. "
                    "The other sites carry on.", path="/#listPanel")
        progress.event("find", f"{src} returned no jobs {QUIET_DAYS} days in a row: it may have changed or be down", level="warn")
    return quiet


def quiet_sites():
    """Sites currently marked as returning nothing (for the dashboard)."""
    return sorted(_load(HEALTH, {}).get("alerted", {}))


# ------------------------------------------------------------------------------------------------ Claude limits

LIMIT_RE = re.compile(r"spend limit|usage limit|usage-credits|rate limit|credit balance|overloaded|quota|"
                      r"insufficient|billing|limit reached|too many requests|\b429\b", re.I)
# Claude Code signed out (its login expired): nothing gets rated or tailored until you sign in again
AUTH_RE = re.compile(r"failed to authenticate|oauth|not logged in|please run /login|invalid api key|"
                     r"authentication_error|\b401\b", re.I)


def signed_out(msg):
    return bool(AUTH_RE.search(msg or ""))


def claude_problem(msg):
    """Tell you (once every 6 hours at most) that Claude has hit your account's limit or Claude Code is signed out.
    Returns True if alerted."""
    out = signed_out(msg)
    if not out and not LIMIT_RE.search(msg or ""):
        return False
    st = _load(STATE, {})
    last = st.get("claude_alert")
    if last and datetime.now() - datetime.fromisoformat(last) < timedelta(hours=6):
        return False
    st["claude_alert"] = datetime.now().isoformat(timespec="seconds")
    _save(STATE, st)
    if out:
        notify.send("Claude Code is signed out", "Nothing can be rated, tailored or sent until you sign in again: open "
                    "Terminal, type claude, then /login.", path="/", priority=5)
    else:
        notify.send("Claude limit reached", "Claude hit your account's limit, so tailoring and answering wait until it "
                    "resets (or add an API key on the dashboard).", path="/", priority=4)
    return True


# ------------------------------------------------------------------------------------------------ screenshots

def shrink(days=SHRINK_AFTER):
    """Full-page screenshots older than `days` become JPEGs (macOS sips); the record's links follow. Returns
    (files shrunk, bytes saved)."""
    if not shutil.which("sips"):
        return 0, 0
    cutoff = datetime.now().timestamp() - days * 86400
    n, saved, renamed = 0, 0, {}
    for png in (ROOT / "applications").glob("*/*.png"):
        if png.stem not in SHOTS or png.stat().st_mtime > cutoff:
            continue
        jpg = png.with_suffix(".jpg")
        r = subprocess.run(["sips", "-s", "format", "jpeg", "-s", "formatOptions", "60", str(png), "--out", str(jpg)],
                           capture_output=True, text=True, timeout=60)
        if r.returncode or not jpg.exists() or jpg.stat().st_size == 0:
            jpg.unlink(missing_ok=True)
            continue
        saved += png.stat().st_size - jpg.stat().st_size
        os.utime(jpg, (png.stat().st_atime, png.stat().st_mtime))  # keep the date it was taken
        png.unlink()
        renamed[f"applications/{png.parent.name}/{png.name}"] = f"applications/{png.parent.name}/{jpg.name}"
        n += 1
    if renamed:
        import ledger
        entries = ledger.load()
        for e in entries:
            if e.get("confirmation") in renamed:
                e["confirmation"] = renamed[e["confirmation"]]
        ledger._save(entries)
    return n, saved


# ------------------------------------------------------------------------------------------------ backups

def backup(today=None, keep=KEEP_BACKUPS):
    """Copy today's record, learned answers, answers file and top list to backups/daily/<date>/; keep `keep` days."""
    today = (today or date.today()).isoformat()
    dest = BACKUPS / today
    dest.mkdir(parents=True, exist_ok=True)
    copied = []
    for rel in BACKED_UP:
        src = ROOT / rel
        if src.is_file():
            shutil.copy2(src, dest / src.name)
            copied.append(src.name)
    if (dest / "answers.toml").exists():
        os.chmod(dest / "answers.toml", 0o600)
    days = sorted(d for d in BACKUPS.iterdir() if d.is_dir() and re.fullmatch(r"\d{4}-\d{2}-\d{2}", d.name))
    for old in days[:-keep]:
        shutil.rmtree(old, ignore_errors=True)
    return copied


def handover_note():
    """The end-of-day handover note ([tracker] handover), and the Excel tracker brought up to date."""
    import handover
    import tracker
    tracker.update()
    return str(handover.write()) if handover.enabled() else "off"


def daily(force=False):
    """Today's housekeeping, once a day. Never raises: housekeeping must not stop a run."""
    st = _load(STATE, {})
    today = date.today().isoformat()
    if st.get("last") == today and not force:
        return None
    out = {}
    for name, fn in (("backup", backup), ("shrink", shrink), ("handover", handover_note)):
        try:
            out[name] = fn()
        except Exception as e:
            out[name] = f"failed: {type(e).__name__}: {e}"
    st = _load(STATE, {})
    st["last"] = today
    _save(STATE, st)
    n, saved = out["shrink"] if isinstance(out["shrink"], tuple) else (0, 0)
    progress.event("report", f"Housekeeping: backed up {len(out['backup']) if isinstance(out['backup'], list) else 0} file(s)"
                   + (f", made {n} old screenshot(s) smaller ({saved // 1_000_000} MB saved)" if n else ""))
    return out


if __name__ == "__main__":
    print(daily(force=True))
