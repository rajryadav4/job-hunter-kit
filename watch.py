#!/usr/bin/env python3
"""
New internship alerts: every hour (launchd, after `python watch.py --install`), check the quick job sources (the GitHub
internship lists and Adzuna's last day) for postings never seen before. New ones that pass every usual check (U.S.,
internship/co-op title, eligibility, never applied) join your pool. The ones posted within [watch] fresh_hours are rated
by Claude right away, and each one rated at least [list] min_fit is sent to your phone. What happens next ([watch] on_new):

  "prepare"  the resume and cover letter are tailored now and wait under Waiting for your OK on the dashboard;
             nothing is sent until you tap Approve (at most [watch] max_prepare per check)
  "list"     they join your top list and go at the next apply time like the rest
  "notify"   just the alert: they stay off the list (apply yourself, e.g. with the Chrome extension)

It is off until you turn it on (the dashboard's Top list tab, or --install). A check skips its turn while the daily
search is running, and never spends Claude tokens when nothing new turned up.

  python watch.py --once                  one check now
  python watch.py --install | --remove    the hourly check on / off
  python watch.py --status
"""
import json
import os
import subprocess
import sys
import tomllib
from datetime import datetime
from pathlib import Path

import approval
import assistant
import fetch_jobs
import ledger
import notify
import progress
import shortlist

ROOT = Path(__file__).resolve().parent
AGENT = "com.jobhunter.watch"
AGENTS = Path.home() / "Library" / "LaunchAgents"
MODES = ("prepare", "list", "notify")
LAST = ROOT / "data" / "watch.json"  # the last check, for the dashboard


def cfg():
    return tomllib.loads((ROOT / "config.toml").read_text())


def settings(c=None):
    w = (c or cfg()).get("watch", {})
    mode = w.get("on_new", "prepare")
    return {"on_new": mode if mode in MODES else "prepare",
            "every_minutes": max(15, int(w.get("every_minutes", 60))),
            "fresh_hours": float(w.get("fresh_hours", 48)), "max_prepare": max(0, int(w.get("max_prepare", 3)))}


def hours_old(j):
    """How long ago it was posted (a listing with no date: since it was first seen, so it counts as new)."""
    age = ledger.age_days(j.get("posted"))
    return 0.0 if age is None else age * 24


def _say(msg, level="info"):
    print(msg, flush=True)
    progress.event("find", f"New internship check: {msg}", level=level)


def _save_last(d):
    LAST.parent.mkdir(exist_ok=True)
    LAST.write_text(json.dumps({"time": datetime.now().astimezone().isoformat(timespec="minutes"), **d}))


def check(c=None):
    """One check. Returns {"new", "fresh", "good", "ready"} (or {"skipped": why})."""
    c = c or cfg()
    w, st = settings(c), shortlist.settings(c)
    d = progress.load()
    if progress.is_active(d) and (d.get("stages") or {}).get("find", {}).get("status") == "running":
        print("The daily search is running: this check waits for the next one")
        return {"skipped": "search running"}
    try:  # career-ops searches first, so this same check reads what it found
        import careerops
        co = careerops.hourly(c)
        if co and co.get("errors"):
            print("career-ops: " + "; ".join(co["errors"]))
    except Exception as e:
        print(f"career-ops: {e}")
    new, _ = fetch_jobs.main(c, pool=True, fast=True)
    pool = shortlist.load()
    now = datetime.now().astimezone().isoformat(timespec="minutes")
    added = [j for j in new if j["id"] not in pool]
    for j in added:
        pool[j["id"]] = {**j, "added": now, "fit": None, "found_by": "new internship check"}
    shortlist.save(pool)
    fresh = [pool[j["id"]] for j in added if hours_old(j) <= w["fresh_hours"]]
    out = {"new": len(added), "fresh": len(fresh), "good": [], "ready": []}
    if not fresh:  # nothing just posted: no Claude call, nothing on the dashboard
        print(f"{len(added)} new posting(s), none posted in the last {w['fresh_hours']:g} hours")
        _save_last(out)
        return out
    if not (st["rate_with_claude"] and assistant.backend()):
        _say(f"{len(fresh)} just posted, not rated: no Claude available (add an API key, or log in to Claude Code)", "warn")
        _save_last(out)
        return out

    joined = progress.is_active()
    progress.ensure_run("new internship check")
    try:
        fetch_jobs.run_each(shortlist.describe, fresh)  # the full posting, so Claude rates the real thing
        detail = {}
        for k, (fit, why) in shortlist.rate(fresh, st, c, detail).items():
            pool[k].update(fit=fit, fit_why=why, rated_at=now, **detail.get(k, {}))
        good = sorted((pool[e["id"]] for e in fresh if (pool[e["id"]].get("fit") or 0) >= st["min_fit"]),
                      key=lambda e: -e["fit"])
        if w["on_new"] != "list":
            for e in good:
                pool[e["id"]]["held"] = w["on_new"]  # off the top list: it waits for you
        shortlist.save(pool)
        shortlist.write_list(pool, st)
        out["good"] = [f"{e['title']} @ {e['company']}" for e in good]
        _say(f"{len(fresh)} just posted, {len(good)} rated {st['min_fit']:g}/10 or better", "ok" if good else "info")

        ready = []
        if w["on_new"] == "prepare":
            import tailor
            for e in good[:w["max_prepare"]]:
                for f in tailor.main(jobs=[e], model=shortlist.model_for(e, st)):
                    approval.hold(f)
                    ready.append(e)
        out["ready"] = [f"{e['title']} @ {e['company']}" for e in ready]

        # one alert for the whole check, only when there's something new and good enough (never answers, keys or codes)
        note = (f"Resume ready for {len(ready)}: Approve on the dashboard, or tap Apply here." if ready else "")
        notify.jobs_alert(good, hours_old=hours_old, note=note)
    finally:
        if not joined:
            progress.end_run("ok")
    _save_last(out)
    return out


# ------------------------------------------------------------------------------------------------ schedule

def plist(every_minutes):
    prog = "".join(f"<string>{a}</string>" for a in ["/bin/bash", str(ROOT / "run_list.sh"), "watch"])
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>{AGENT}</string>
  <key>ProgramArguments</key><array>{prog}</array>
  <key>StartInterval</key><integer>{every_minutes * 60}</integer>
  <key>WorkingDirectory</key><string>{ROOT}</string>
  <key>StandardOutPath</key><string>{ROOT / 'logs' / 'watch.log'}</string>
  <key>StandardErrorPath</key><string>{ROOT / 'logs' / 'watch.log'}</string>
</dict></plist>
"""


def _launchctl(*args):
    return subprocess.run(["launchctl", *args], capture_output=True, text=True, timeout=30)


def install():
    import platforms
    w = settings()
    if platforms.LINUX:  # a server: a systemd user timer
        platforms.linux_install("watch", "watch", every_minutes=w["every_minutes"])
        return f"New internship check on: every {w['every_minutes']} minutes ({w['on_new']})"
    if not platforms.MAC:
        raise RuntimeError("The hourly check is set up for macOS and Linux; elsewhere run `python watch.py --once` from a scheduler")
    AGENTS.mkdir(parents=True, exist_ok=True)
    (ROOT / "logs").mkdir(exist_ok=True)
    p = AGENTS / f"{AGENT}.plist"
    p.write_text(plist(w["every_minutes"]))
    uid = os.getuid()
    _launchctl("bootout", f"gui/{uid}/{AGENT}")
    if _launchctl("bootstrap", f"gui/{uid}", str(p)).returncode:
        _launchctl("load", "-w", str(p))
    return f"New internship check on: every {w['every_minutes']} minutes ({w['on_new']})"


def remove():
    import platforms
    if platforms.LINUX:
        platforms.linux_remove("watch")
        return "New internship check off"
    _launchctl("bootout", f"gui/{os.getuid()}/{AGENT}")
    (AGENTS / f"{AGENT}.plist").unlink(missing_ok=True)
    return "New internship check off"


def installed():
    import platforms
    if platforms.LINUX:
        return platforms.linux_installed("watch")
    return (AGENTS / f"{AGENT}.plist").exists()


def status():
    try:
        last = json.loads(LAST.read_text())
    except Exception:
        last = {}
    return {"on": installed(), **settings(), "last": last}


def main(argv):
    if "--once" in argv:
        print(json.dumps(check(), indent=1))
    elif "--install" in argv:
        print(install())
    elif "--remove" in argv:
        print(remove())
    elif "--status" in argv:
        print(json.dumps(status(), indent=1))
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
