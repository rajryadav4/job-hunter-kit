#!/usr/bin/env python3
"""
Job Hunter dashboard: control everything from your browser instead of the terminal.

    python dashboard.py            (or double-click "Job Hunter.command")
    -> opens http://127.0.0.1:8787

Listens on 127.0.0.1 (this Mac). With [remote] tailscale = true it also listens on this Mac's Tailscale
address, so your phone can open it from anywhere over your private Tailscale network; those requests need the
secret key in the phone link (JH_DASHBOARD_KEY in .env). Uses Python's built-in web server.

setup_app.sh keeps it running in the background and adds a "Job Hunter" app to your Applications folder.
"""
import hmac
import json
import mimetypes
import os
import re
import secrets
import subprocess
import sys
import threading
import urllib.error
import urllib.request
import time
import tomllib
import webbrowser
from datetime import datetime
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlencode, urlparse

import icon
import ledger
import notify
import progress
import status

ROOT = Path(__file__).resolve().parent
PORT = int(os.environ.get("JH_PORT", "8787"))
LOG = ROOT / "logs" / "dashboard_task.log"
AGENTS = Path.home() / "Library" / "LaunchAgents"
PY = sys.executable

TASKS = {  # button -> command (run from the project folder)
    "everything": ["/bin/bash", "run.sh"],
    "find": [PY, "fetch_jobs.py"],
    "tailor": [PY, "tailor.py"],
    "apply": [PY, "apply.py", "--auto", "--watch"],    # you're at the dashboard: visible browser, waits for you
    "report": [PY, "morning_report.py"],
    "finish": [PY, "apply.py", "--finish", "--watch"],  # + folder names: Finish / Try again
    "import": [PY, "import_jobs.py"],          # + --request <file> [--watch] [--practice]
    "refresh": [PY, "shortlist.py", "--refresh"],          # search every site, rate, rebuild your top list
    "listapply": [PY, "shortlist.py", "--watch", "--apply"],  # + N: the next N on your top list, now
    "approved": [PY, "apply.py", "--approved", "--watch"],    # batch approval: the ones you approved, sent now
    "bank": [PY, "setup_profile.py", "--bank"],               # setup: your master resume bank, from your resume
    "careerops": [PY, "careerops.py", "--search"],            # + --everywhere --days N: search with career-ops
    "ashby": [PY, "ashby_list.py", "--search"],               # Find jobs: every U.S. company hiring on Ashby
}
TASK_NAMES = {"everything": "Run everything", "find": "Find jobs", "tailor": "Tailor resumes",
              "apply": "Apply", "report": "Make report", "finish": "Finish applying", "import": "Apply to your jobs",
              "refresh": "Refresh the top list", "listapply": "Apply from the top list",
              "approved": "Send the approved applications", "bank": "Build your master resume bank",
              "careerops": "Search with career-ops", "ashby": "Search the Ashby companies"}

# Settings the page can change: (section, key, kind, allowed)
SETTINGS = {
    "auto_apply.mode": ("auto_apply", "mode", "choice", ["off", "dry-run", "submit"]),
    "search.top_n_to_tailor": ("search", "top_n_to_tailor", "int", (1, 20)),
    "auto_apply.max_submits_per_day": ("auto_apply", "max_submits_per_day", "int", (1, 80)),
    "search.min_fit_to_apply": ("search", "min_fit_to_apply", "int", (0, 10)),
    "search.min_ats_to_apply": ("search", "min_ats_to_apply", "int", (0, 100)),
    "profile.tailor_model": ("profile", "tailor_model", "choice", ["opus", "sonnet"]),
    "search.max_age_days": ("search", "max_age_days", "int", (1, 30)),
    "search.available_from": ("search", "available_from", "date", None),
    "selection.until_sent": ("selection", "until_sent", "bool", None),
    "selection.count_only_automatic": ("selection", "count_only_automatic", "bool", None),
    "selection.proven_sites_first": ("selection", "proven_sites_first", "bool", None),
    "selection.max_tailored": ("selection", "max_tailored", "int", (5, 60)),
    "assistant.enabled": ("assistant", "enabled", "bool", None),
    "auto_apply.answer_optional_questions": ("auto_apply", "answer_optional_questions", "bool", None),
    "auto_apply.review_claude_answers": ("auto_apply", "review_claude_answers", "int", (0, 50)),
    "list.min_fit": ("list", "min_fit", "int", (1, 10)),
    "list.size": ("list", "size", "int", (10, 300)),
    "list.per_day": ("list", "per_day", "int", (1, 80)),
    "list.times": ("list", "times", "times", None),
    "list.rate_model": ("list", "rate_model", "choice", ["sonnet", "haiku", "opus"]),
    "list.prepare_ahead": ("list", "prepare_ahead", "bool", None),
    "watch.on_new": ("watch", "on_new", "choice", ["prepare", "list", "notify"]),
    "watch.max_prepare": ("watch", "max_prepare", "int", (0, 10)),
    "assistant.model": ("assistant", "model", "choice", ["claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-5-5"]),
    "assistant.max_steps_per_job": ("assistant", "max_steps_per_job", "int", (3, 30)),
    "notify.mac": ("notify", "mac", "bool", None),
    "notify.phone": ("notify", "phone", "bool", None),
    "notify.progress_every": ("notify", "progress_every", "int", (0, 20)),
    "notify.morning_report": ("notify", "morning_report", "bool", None),
    "remote.tailscale": ("remote", "tailscale", "bool", None),
    "remote.stay_awake_on_battery": ("remote", "stay_awake_on_battery", "bool", None),
    "approval.mode": ("approval", "mode", "choice", ["auto", "batch"]),
    "approval.batch_size": ("approval", "batch_size", "int", (1, 40)),
    "tracker.follow_up_days": ("tracker", "follow_up_days", "int", (0, 30)),
    "tracker.excel": ("tracker", "excel", "bool", None),
    "tracker.handover": ("tracker", "handover", "bool", None),
    "resume_formats.choose": ("resume_formats", "choose", "choice", ["auto", "claude", "jake", "trevor", "amazon", "mscs"]),
    "resume_formats.coop_format": ("resume_formats", "coop_format", "choice", ["mscs", "jake", "trevor", "amazon", "none"]),
    "resume_formats.trial_runs": ("resume_formats", "trial_runs", "int", (0, 30)),
}
REMOTE = {"srv": None, "ip": None}  # the listener on the Tailscale address
AWAKE = {"proc": None}  # caffeinate, while "stay awake on battery" is on

state = {"task": None, "proc": None, "started": None, "finished": None, "exit": None}
lock = threading.Lock()


# ---------------------------------------------------------------- helpers
def config():
    return tomllib.loads((ROOT / "config.toml").read_text())


def set_config(section, key, value):
    """Change one `key = value` line inside [section], keeping comments and layout."""
    p = ROOT / "config.toml"
    lines = p.read_text().splitlines(keepends=True)
    cur, done = None, False
    for i, line in enumerate(lines):
        m = re.match(r"\s*\[([^\]]+)\]\s*$", line)
        if m:
            cur = m.group(1).strip()
            continue
        if cur == section and re.match(rf"\s*{re.escape(key)}\s*=", line):
            comment = re.search(r"\s+#.*$", line.rstrip("\n"))
            val = ("true" if value else "false") if isinstance(value, bool) else \
                  f'"{value}"' if isinstance(value, str) else json.dumps(value) if isinstance(value, list) else str(value)
            lines[i] = f"{key} = {val}" + (comment.group(0) if comment else "") + "\n"
            done = True
            break
    if not done:
        raise ValueError(f"{section}.{key} not found in config.toml")
    p.write_text("".join(lines))
    tomllib.loads(p.read_text())  # still valid


def schedule_info():
    def hour_min(label):
        p = AGENTS / f"{label}.plist"
        if not p.exists():
            return None
        t = p.read_text()
        h = re.search(r"<key>Hour</key><integer>(\d+)</integer>", t)
        m = re.search(r"<key>Minute</key><integer>(\d+)</integer>", t)
        return f"{int(h.group(1)):02d}:{int(m.group(1)):02d}" if h and m else "?"
    night, morning = hour_min("com.jobhunter.night"), hour_min("com.jobhunter.morning")
    wake = ""
    try:
        out = subprocess.run(["pmset", "-g", "sched"], capture_output=True, text=True, timeout=5).stdout
        m = re.search(r"wakepoweron at (\d+:\d+[AP]M)", out) or re.search(r"wake(?:orpoweron)? at (\S+)", out)
        wake = m.group(1) if m else ""
    except Exception:
        pass
    lst = None  # the top list's schedule replaces the nightly run: say so instead of "off"
    if hour_min("com.jobhunter.list-apply"):
        import shortlist
        st = shortlist.settings()
        lst = {"times": st["times"], "refresh": st["refresh_at"]}
    return {"on": bool(night), "night": night, "morning": morning, "wake": wake, "list": lst}


def latest(pattern):
    files = sorted((ROOT / "reports").glob(pattern), key=lambda p: p.stat().st_mtime)
    return files[-1] if files else None


def app_rows():
    rows = []
    for r in status.collect():
        f = ROOT / "applications" / r["folder"]
        files = {}
        import housekeeping
        for name, path in [("resume", r.get("resume")), ("answers", "answers_used.md"), ("notes", "notes.md"),
                           ("before", housekeeping.shot(f, "before_submit")), ("after", housekeeping.shot(f, "after_submit"))]:
            if path and (f / path).exists():
                files[name] = f"/files/applications/{r['folder']}/{path}"
        if r["status"] in ("Needs you", "Waiting for your code"):  # a picture of where it stopped
            try:
                last = json.loads((f / "steps.json").read_text())[-1]["img"]
                stuck = f"steps/{last}"
            except Exception:
                stuck = next((n for n in (housekeeping.shot(f, b) for b in ("error", "after_submit", "before_submit")) if n), "")
            if stuck and (f / stuck).exists():
                files["stuck"] = f"/files/applications/{r['folder']}/{stuck}"
        if r["status"] == "Needs you":  # Claude's answers waiting for you to check them
            try:
                rev = json.loads((f / "claude_review.json").read_text())
                if not rev.get("approved"):
                    r["review"] = rev.get("answers", [])
            except Exception:
                pass
        cl = next(iter(f.glob("*_Cover_Letter.pdf")), None)
        if cl:
            files["cover"] = f"/files/applications/{r['folder']}/{cl.name}"
        fit = re.search(r"Fit:\s*(\d+)/10", r.get("head", ""))
        ats = re.search(r"->\s*([\d.]+)%", r.get("head", ""))
        rows.append({**r, "files": files, "fit": int(fit.group(1)) if fit else None,
                     "ats": float(ats.group(1)) if ats else None,
                     "mtime": f.stat().st_mtime})
    rows.sort(key=lambda r: (r.get("when") or "", r["mtime"]), reverse=True)
    return rows


def code_jobs():
    """Applications waiting for the code an employer emailed you, and the one being finished right now."""
    jobs = []
    for f in sorted((ROOT / "applications").glob("*/code.flag")):
        d = f.parent
        if (d / "submitted.flag").exists() or (d / "skipped.flag").exists():
            continue
        try:
            j = json.loads((d / "job.json").read_text())
        except Exception:
            j = {}
        jobs.append({"folder": d.name, "title": j.get("title", d.name), "company": j.get("company", ""),
                     "url": j.get("url", ""), "since": f.read_text().strip()})
    waiting = None
    try:
        w = json.loads((ROOT / "data" / "code_wait.json").read_text())
        if datetime.fromisoformat(w["until"]) > datetime.now():
            waiting = w
    except Exception:
        pass
    return jobs, waiting


def handoff():
    """The application waiting for you to finish it in the visible browser window (watch mode), if any."""
    try:
        h = json.loads((ROOT / "data" / "handoff.json").read_text())
        return h if datetime.fromisoformat(h["until"]) > datetime.now() else None
    except Exception:
        return None


def parked():
    """Applications open in the browser right where they need you (while that run is waiting)."""
    try:
        items = json.loads((ROOT / "data" / "parked.json").read_text()) if progress.is_active() else []
    except Exception:
        return []
    try:  # what you chose that the run hasn't acted on yet: shown on its job until it has
        d = json.loads((ROOT / "data" / "parked_in.json").read_text())
    except Exception:
        d = {}
    for x in items:
        if d.get("folder") and d.get("folder") == x.get("folder"):
            x["pending"] = d.get("action")
    return items


def import_result():
    try:
        import import_jobs
        return import_jobs.current_result(json.loads((ROOT / "data" / "import" / "last_result.json").read_text()))
    except Exception:
        return None


def tonight():
    """The links / spreadsheet saved for tonight's run (None: the usual search)."""
    try:
        t = json.loads((ROOT / "data" / "tonight.json").read_text())
        return {"links": len(t.get("links", [])), "files": [Path(f).name.split("-", 2)[-1] for f in t.get("files", [])],
                "saved": t.get("saved", ""), "plan": (t.get("plan") or {}).get("summary", "")}
    except Exception:
        return None


def phone_info(local):
    topic = env_get("JH_NTFY_TOPIC")
    if not notify.valid_topic(topic):  # a long random name: anyone who knows it can read the alerts
        topic = "jobhunter-" + secrets.token_hex(12)
        env_set("JH_NTFY_TOPIC", topic)
    on = bool(config().get("remote", {}).get("tailscale", False))
    return {"topic": topic, "subscribe": f"{notify.server()}/{topic}", "remote_on": on, "battery": on_battery(),
            "awake": bool(config().get("remote", {}).get("stay_awake_on_battery", False)),
            "tailscale_ip": REMOTE["ip"] or tailscale_ip(), "listening": bool(REMOTE["srv"]),
            # the secret link is shown only on this Mac
            "link": notify.link("/", with_key=True) if local and REMOTE["srv"] else None,
            "ext_key": dashboard_key() if local else None}  # pairs the Chrome extension (this Mac only)


def snapshot(local=True):
    check_run()
    c = config()
    rows = app_rows()
    counts = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    jobs = latest("jobs_*.md")
    found = None
    if jobs:
        m = re.search(r"\*\*(\d+) new matching jobs\*\* out of (\d+) scanned", jobs.read_text())
        found = {"new": int(m.group(1)), "scanned": int(m.group(2)),
                 "when": datetime.fromtimestamp(jobs.stat().st_mtime).strftime("%b %d, %I:%M %p")} if m else None
    morning = latest("morning/report_*.html")
    codes, waiting = code_jobs()
    with lock:
        running = state["task"] if state["proc"] and state["proc"].poll() is None else None
        if not running and progress.is_active() and alive(progress.load().get("pid") or 0):
            running = "earlier"  # started before the dashboard restarted
        last = {"task": state["task"], "exit": state["exit"], "finished": state["finished"]}
    return {
        "counts": counts, "rows": rows, "found": found,
        "jobs_report": f"/files/reports/{jobs.name}" if jobs else None,
        "morning": f"/files/reports/morning/{morning.name}" if morning else None,
        "settings": {k: c.get(s, {}).get(key) for k, (s, key, _, _) in SETTINGS.items()},
        "schedule": schedule_info(),
        "running": running, "last": last, "task_names": TASK_NAMES,
        "codes": codes, "code_wait": waiting, "phone": phone_info(local), "handoff": handoff(), "tonight": tonight(), "result": import_result(), "parked": parked(),
    }


def start_task(name, args=()):
    with lock:
        if state["proc"] and state["proc"].poll() is None:
            return False, f"{TASK_NAMES.get(state['task'], state['task'])} is still running"
        run = progress.load()
        if progress.is_active(run):
            if parked():
                return False, ("Some applications are open in the browser, waiting for you: finish or skip them in "
                               "Needs you, or tap Close them all")
            return False, f"A run started by {run.get('trigger', 'the schedule')} is still in progress"
        if name != "everything":  # run.sh starts its own run; single steps get one here
            progress.start_run(f"dashboard: {TASK_NAMES[name]}")
        LOG.parent.mkdir(exist_ok=True)
        fh = open(LOG, "w")
        fh.write(f"▶ {TASK_NAMES[name]} started {datetime.now():%I:%M:%S %p}\n")
        fh.flush()
        env = {**os.environ, "PYTHONUNBUFFERED": "1", "JH_TRIGGER": "dashboard",
               "PATH": f"{Path.home()}/.local/bin:/opt/homebrew/bin:/usr/local/bin:/Library/TeX/texbin:"
                       + os.environ.get("PATH", "")}
        # its own session: a restart of the dashboard (an update, a crash) doesn't stop the run
        state.update(task=name, started=time.time(), finished=None, exit=None,
                     proc=subprocess.Popen(TASKS[name] + list(args), cwd=ROOT, stdout=fh, stderr=subprocess.STDOUT, env=env,
                                           start_new_session=True))
        if name != "everything":
            progress.set_field("pid", state["proc"].pid)
        (ROOT / "data" / "last_task.json").write_text(json.dumps({"task": name, "args": list(args)}))
        threading.Thread(target=_watch, args=(state["proc"], fh), daemon=True).start()
        return True, "started"


def alive(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except PermissionError:
        return True
    except Exception:
        return False


def check_run():
    """A run that says "running" but whose process is gone stopped without finishing: say so, once."""
    run = progress.load()
    mine = state["proc"]  # started from here: _watch ends it with what really happened (you pressed Stop...)
    if mine and str(mine.pid) == str(run.get("pid")):
        return
    if run.get("status") == "running" and run.get("pid") and not alive(run["pid"]):
        progress.event("run", "The run stopped before it finished (Job Hunter was restarted or something crashed). "
                       "Nothing more was sent. Tap Run it again to continue.", level="error")
        progress.end_run("error")
        progress.set_field("interrupted", True)
        notify.send("Run stopped", "The run stopped before it finished. Open the dashboard and tap Run it again.", path="/", priority=4)


def _watch(proc, fh):
    code = proc.wait()
    if state.get("task") != "everything" or code != 0:
        try:
            if progress.is_active():
                progress.end_run("ok" if code == 0 else "stopped" if code in (-15, -9) else "error")  # Stop sends SIGTERM
        except Exception:
            pass
    fh.write(f"\n■ finished {datetime.now():%I:%M:%S %p} (exit {code})\n")
    fh.close()
    with lock:
        state.update(finished=datetime.now().strftime("%I:%M %p"), exit=code)


def stop_task():
    """Stop the run and everything it started (Claude, the browser), even one started before a dashboard restart."""
    with lock:
        p = state["proc"]
        pid = p.pid if p and p.poll() is None else progress.load().get("pid")
        if pid and alive(pid):
            try:
                os.killpg(int(pid), 15)
            except Exception:
                os.kill(int(pid), 15)
            progress.event("run", "Stopped from the dashboard", level="warn")
            return True
    return False


def applied_snapshot():
    ledger.backfill()  # include anything submitted before the ledger existed
    entries = sorted(ledger.load(), key=lambda e: e.get("applied_at", ""), reverse=True)
    now = datetime.now().astimezone()
    def ts(e):
        try:
            return datetime.fromisoformat(e["applied_at"])
        except Exception:
            return None
    today = [e for e in entries if ts(e) and ts(e).date() == now.date()]
    week = [e for e in entries if ts(e) and (now - ts(e)).days < 7]
    ages = [e["age_days"] for e in entries if e.get("age_days") is not None]
    days = ledger.follow_up_days()
    for e in entries:
        e["follow_up"] = ledger.follow_up(e, days)
    due = ledger.follow_ups_due(entries, days=days)
    return {"entries": entries, "follow_ups": [{k: e.get(k) for k in ("key", "company", "title", "url", "applied_at", "follow_up",
                                                                     "next_step")} for e in due],
            "excel": __import__("tracker").available(), "stats": {
        "total": len(entries), "today": len(today), "week": len(week),
        "avg_age": round(sum(ages) / len(ages), 1) if ages else None,
        "research": sum(1 for e in entries if e.get("kind") == "research"),
        "auto": sum(1 for e in entries if e.get("by") == "auto"),
        "unconfirmed": sum(1 for e in entries if not e.get("confirmed", True))},
        "responses": ledger.response_stats(entries)}


def applied_csv():
    import csv, io
    cols = ["applied_at", "company", "title", "location", "kind", "posted", "age_days", "source", "format", "fit", "score",
            "ats_before", "ats_after", "follow_up", "next_step", "resume", "cover_letter", "by", "confirmed", "note", "response", "response_at", "url"]
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    for e in sorted(ledger.load(), key=lambda e: e.get("applied_at", ""), reverse=True):
        w.writerow({**e, "follow_up": ledger.follow_up(e)})
    return buf.getvalue()


def env_get(key):
    p = ROOT / ".env"
    if p.exists():
        for line in p.read_text().splitlines():
            if line.strip().startswith(key + "="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def env_set(key, value):
    """Write KEY=value into .env (kept only on this Mac), replacing any old value; empty value removes it."""
    p = ROOT / ".env"
    lines = [l for l in (p.read_text().splitlines() if p.exists() else []) if not l.strip().startswith(key + "=")]
    if value:
        lines.append(f"{key}={value}")
    p.write_text("\n".join(lines) + "\n")
    os.chmod(p, 0o600)
    if value:
        os.environ[key] = value
    else:
        os.environ.pop(key, None)


def helper_status():
    import shutil
    key = env_get("ANTHROPIC_API_KEY")
    return {"api_key": bool(key), "key_hint": f"…{key[-4:]}" if len(key) > 8 else "",
            "claude_code": bool(shutil.which("claude")),
            "using": "Claude API" if key else ("Claude Code login" if shutil.which("claude") else "nothing (add a key)")}


def test_key():
    import assistant
    key = env_get("ANTHROPIC_API_KEY")
    if not key:
        return False, "No API key saved"
    os.environ["ANTHROPIC_API_KEY"] = key
    model = config().get("assistant", {}).get("model", "claude-sonnet-5-5")
    body = json.dumps({"model": model, "max_tokens": 10, "messages": [{"role": "user", "content": "Reply with OK"}]}).encode()
    base = os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com").rstrip("/")
    req = urllib.request.Request(f"{base}/v1/messages", data=body, method="POST", headers={
        "content-type": "application/json", "x-api-key": key, "anthropic-version": "2023-06-01"})
    try:
        import ssl
        try:
            import certifi
            ctx = ssl.create_default_context(cafile=certifi.where())
        except ImportError:
            ctx = ssl.create_default_context()
        with urllib.request.urlopen(req, timeout=30, context=ctx) as r:
            json.loads(r.read().decode())
        return True, f"The key works with {model}"
    except urllib.error.HTTPError as e:
        return False, {401: "The key was rejected (check it was copied fully)", 403: "The key isn't allowed to use this model",
                       429: "Rate limit or no credit left on the account"}.get(e.code, f"Claude API error {e.code}")
    except Exception as e:
        return False, f"Couldn't reach the Claude API: {e}"


def progress_snapshot(since):
    run = progress.load()
    items, total = progress.feed(since)
    try:
        scr = json.loads((ROOT / "data" / "screened.json").read_text())
    except Exception:
        scr = {"items": [], "stats": {}}
    groups = {}
    for it in scr.get("items", []):
        groups.setdefault(it["category"], []).append(it)
    return {"run": run, "active": progress.is_active(run), "feed": items, "feed_total": total,
            # eligibility reasons first, then "didn't make this run's top N / research limit"
            "skipped": sorted(([k, v] for k, v in groups.items()),
                              key=lambda kv: (kv[0].startswith(("Not in this run", "Research limit")), -len(kv[1]))),
            "skip_stats": scr.get("stats", {}), "skip_time": scr.get("time")}


def schedule(action, night=1, morning=7):
    if action == "remove":
        cmd = ["/bin/bash", "setup_schedule.sh", "remove"]
    else:
        cmd = ["/bin/bash", "setup_schedule.sh", "--no-wake", str(night), str(morning)]
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=60)
    out = (r.stdout + r.stderr).strip()
    if action != "remove" and r.returncode == 0:
        import shortlist
        if shortlist.installed():  # one or the other: both at 3:00 AM collide ("another run was still going")
            shortlist.remove()
            out += "\nYour top list's apply times were turned off: the nightly run replaces them (turn them on again under Your top list)."
            progress.event("run", "Nightly run on: your top list's apply times were turned off (one or the other)", level="warn")
    return r.returncode == 0, out


def tailscale_ip():
    """This computer's Tailscale address (100.64.0.0/10), or None when Tailscale isn't connected. A Linux server has
    no ifconfig by default: ask tailscale itself, then `ip`."""
    out = ""
    for cmd in (["tailscale", "ip", "-4"], ["ip", "-4", "addr"], ["ifconfig"]):
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
            out += "\n" + re.sub(r"^(100\.)", r"inet \1", r.stdout, flags=re.M) if cmd[0] == "tailscale" else "\n" + r.stdout
        except Exception:
            continue
    for ip in re.findall(r"inet (100\.\d+\.\d+\.\d+)", out):
        if 64 <= int(ip.split(".")[1]) <= 127:
            return ip
    return None


def dashboard_key():
    key = env_get("JH_DASHBOARD_KEY")
    if not key:
        key = secrets.token_urlsafe(24)
        env_set("JH_DASHBOARD_KEY", key)
    return key


def remote_loop():
    """Listen on the Tailscale address while [remote] tailscale = true and Tailscale is connected."""
    url_file = ROOT / "data" / "remote_url.txt"
    while True:
        try:
            want = bool(config().get("remote", {}).get("tailscale", False))
            ip = tailscale_ip() if want else None
            if REMOTE["srv"] and ip != REMOTE["ip"]:
                REMOTE["srv"].shutdown()
                REMOTE["srv"].server_close()
                REMOTE.update(srv=None, ip=None)
                url_file.unlink(missing_ok=True)
            if ip and not REMOTE["srv"]:
                dashboard_key()
                srv = ThreadingHTTPServer((ip, PORT), H)
                srv.remote = True
                threading.Thread(target=srv.serve_forever, daemon=True).start()
                REMOTE.update(srv=srv, ip=ip)
                url_file.parent.mkdir(exist_ok=True)
                url_file.write_text(f"http://{ip}:{PORT}")
                print(f"Phone access over Tailscale: http://{ip}:{PORT} (needs the secret link)")
            if not want:
                url_file.unlink(missing_ok=True)
        except Exception as e:
            print(f"Tailscale listener: {e}")
        time.sleep(20)


def on_battery():
    try:
        return "Battery Power" in subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True, timeout=5).stdout
    except Exception:
        return False


QUEUE_LOCK = threading.Lock()


def run_queue():
    """Apply to the next batch from the apply queue when nothing else is running (headless, like an apply time:
    anything that needs you goes to Needs you). Called after each Apply tap and every half minute."""
    import webapp
    if not QUEUE_LOCK.acquire(blocking=False):
        return
    try:
        with lock:
            busy = state["proc"] is not None and state["proc"].poll() is None
        if busy or progress.is_active() or not webapp.queue():
            return
        batch, practice = webapp.take_batch()
        if batch:
            # your own Apply taps: tried even if they break your usual rules (fetch_jobs.hard_stop still applies);
            # a format chosen in a job's details rides along in the request file
            req = ROOT / "data" / "import" / f"queue-{datetime.now():%Y%m%d-%H%M%S}.json"
            req.parent.mkdir(parents=True, exist_ok=True)
            req.write_text(json.dumps({"links": [x["url"] for x in batch],
                                       "formats": {x["url"]: x["format"] for x in batch if x.get("format")}}))
            ok, msg = start_task("import", ["--request", str(req), "--anyway"] + (["--practice"] if practice else []))
            if not ok:  # something started meanwhile: put them back
                webapp.enqueue(batch, practice)
    except Exception as e:
        print(f"apply queue: {e}")
    finally:
        QUEUE_LOCK.release()


ACTIONS_STATE = ROOT / "data" / "ntfy_actions.json"


def handle_action(body):
    """One request from a phone alert's button: queue its jobs (signature checked first). Returns a reply, or ''."""
    import webapp
    act = notify.parse_action(body)
    if not act:
        return ""
    queued, waiting = webapp.apply_from_phone(act[1])
    threading.Thread(target=run_queue, daemon=True).start()
    msg = (f"{queued} job(s) added to the apply queue ({waiting} waiting). Job Hunter applies in the background; anything "
           "that needs you shows up under Needs you." if queued else "Those jobs are already in the apply queue, or gone.")
    notify.send("Applying from your phone", msg, path="/#activity")
    return msg


def actions_loop():
    """Phone buttons in new-job alerts ("Apply to these") reach this Mac through ntfy, without Tailscale: listen on the
    action topic (JH_NTFY_TOPIC + "-do") and handle each signed request once ([notify] phone_actions)."""
    while True:
        try:
            on = notify.cfg().get("phone_actions", True) and notify.action_topic() and notify.env("JH_DASHBOARD_KEY")
        except Exception:
            on = False
        if not on or os.environ.get("JH_NO_NETWORK") == "1":
            time.sleep(300)
            continue
        try:
            st = json.loads(ACTIONS_STATE.read_text())
        except Exception:
            st = {}
        try:
            url = f"{notify.server()}/{notify.action_topic()}/json?since={st.get('last_id') or '15m'}"
            with urllib.request.urlopen(url, timeout=120, context=notify.ssl_context()) as r:  # ntfy keeps it open
                for raw in r:
                    ev = json.loads(raw or b"{}")
                    if ev.get("event") != "message":
                        continue
                    st["last_id"] = ev.get("id")
                    ACTIONS_STATE.parent.mkdir(exist_ok=True)
                    ACTIONS_STATE.write_text(json.dumps(st))
                    handle_action(ev.get("message", ""))
        except Exception as e:
            print(f"phone buttons: {e}")
            time.sleep(30)


def send_approved():
    """Every application you approved (or tapped Apply on) and that isn't sent yet goes to the apply queue, which sends
    it as soon as nothing else is running. Nothing you OK'd waits for an apply time that may never come."""
    import approval
    import webapp
    try:
        items = approval.queue_items(approval.to_send())
        if items:
            webapp.enqueue(items)
        threading.Thread(target=run_queue, daemon=True).start()
    except Exception as e:
        print(f"approved -> apply queue: {e}")


def queue_loop():
    while True:
        time.sleep(30)
        import approval
        if not approval.batch() and approval.to_send():  # approved earlier (or while something else ran): send them now
            send_approved()
        run_queue()


def awake_loop():
    """Keep the Mac from idle-sleeping on battery while [remote] stay_awake_on_battery is on (plugged in it never
    idle-sleeps anyway). caffeinate stops by itself if the dashboard stops."""
    while True:
        try:
            want = bool(config().get("remote", {}).get("stay_awake_on_battery", False))
            running = AWAKE["proc"] is not None and AWAKE["proc"].poll() is None
            if want and not running and sys.platform == "darwin":  # a server never sleeps: nothing to do there
                AWAKE["proc"] = subprocess.Popen(["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())])
            elif not want and running:
                AWAKE["proc"].terminate()
                AWAKE["proc"] = None
        except Exception as e:
            print(f"stay awake: {e}")
        time.sleep(15)


def manifest(key):
    return {"name": "Job Hunter", "short_name": "Job Hunter", "display": "standalone",
            # a home-screen app keeps its own cookies, so its start link carries the key
            "start_url": "/?" + urlencode({"key": key}) if key else "/",
            "background_color": "#eef1f4", "theme_color": "#2d5be3",
            "icons": [{"src": "/icon.png?s=192", "sizes": "192x192", "type": "image/png"},
                      {"src": "/icon.png?s=512", "sizes": "512x512", "type": "image/png"}]}


ICONS = {}


def icon_bytes(size):
    size = size if size in (180, 192, 512) else 180
    if size not in ICONS:
        ICONS[size] = icon.png(size, rounded=False)
    return ICONS[size]


# ---------------------------------------------------------------- web server
class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else (json.dumps(body) if ctype == "application/json" else body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype.startswith(("text", "application/json")) else ""))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    @property
    def remote(self):
        return getattr(self.server, "remote", False)

    def gate(self):
        """Requests over Tailscale need the secret key: once in the link (?key=...), then from a cookie.
        Returns True when the request may go on; otherwise it has already been answered."""
        if not self.remote:
            return True
        key = env_get("JH_DASHBOARD_KEY")
        u = urlparse(self.path)
        given = parse_qs(u.query).get("key", [""])[0]
        if key and given and hmac.compare_digest(given, key):
            rest = {k: v for k, v in parse_qs(u.query).items() if k != "key"}
            self.send_response(302)
            self.send_header("Set-Cookie", f"jh_key={key}; Max-Age=31536000; Path=/; HttpOnly; SameSite=Lax")
            self.send_header("Location", u.path + (f"?{urlencode(rest, doseq=True)}" if rest else ""))
            self.send_header("Content-Length", "0")
            self.end_headers()
            return False
        jar = SimpleCookie(self.headers.get("Cookie") or "")
        if key and "jh_key" in jar and hmac.compare_digest(jar["jh_key"].value, key):
            return True
        import glass
        self.send(401, glass.page("Job Hunter", "<main style='max-width:480px;margin:0 auto;padding:28px 16px'><div class='top'>"
                                  f"<h1 style='font-size:28px;margin:0'>Job Hunter</h1>{glass.TOGGLE}</div><section class='card' style='margin-top:18px'>"
                                  "<p style='margin:0'>Open the phone link from the dashboard on your Mac (Settings → Phone and notifications "
                                  "→ Copy, then open it on this phone). It contains a secret key; after that this phone is remembered.</p>"
                                  "</section></main>"), "text/html")
        return False

    def app_get(self, u):
        """GET /api/app/...: data for the main screens (webapp.py)."""
        import webapp
        q = parse_qs(u.query)
        try:
            if u.path == "/api/app/jobs":
                return self.send(200, webapp.jobs_feed())
            if u.path == "/api/app/resumes":
                return self.send(200, webapp.resumes())
            if u.path == "/api/app/diff":
                return self.send(200, webapp.resume_diff(q.get("folder", [""])[0], q.get("base", [None])[0]))
            if u.path == "/api/app/pipeline":
                m = q.get("months", ["6"])[0]
                return self.send(200, webapp.pipeline(int(m) if m.isdigit() else 6))
            if u.path == "/api/app/tracker.csv":
                data = webapp.export_tracker_csv().encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/csv; charset=utf-8")
                self.send_header("Content-Disposition", f'attachment; filename="job-hunter-tracker-{datetime.now():%Y-%m-%d}.csv"')
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if u.path == "/api/app/inbox":
                return self.send(200, {"messages": webapp.inbox(), "categories": [c for c, _ in webapp.CATEGORIES] + ["Other"]})
            if u.path == "/api/app/companies":
                return self.send(200, {"companies": webapp.companies()})
            if u.path == "/api/app/autoapply":
                return self.send(200, webapp.auto_apply())
            if u.path == "/api/app/queue":
                return self.send(200, {"queue": webapp.queue()})
            if u.path == "/api/app/careerops":
                return self.send(200, webapp.careerops())
            if u.path == "/api/app/ashby":
                return self.send(200, webapp.ashby())
            if u.path == "/api/app/job":  # the job details panel
                d = webapp.job_detail(q.get("id", [""])[0])
                return self.send(200, d) if d else self.send(404, {"error": "That job isn't in your matches any more"})
            if u.path == "/api/app/saved":
                return self.send(200, webapp.saved_jobs())
            if u.path == "/api/app/new":  # the New jobs tab: the last 6 hours, or what the slider says (1 to 24)
                h = q.get("hours", [""])[0]
                return self.send(200, webapp.new_jobs(float(h) if h.replace(".", "", 1).isdigit() else None))
            if u.path == "/api/app/applying":  # the Dashboard's Currently applying panel
                return self.send(200, webapp.applying())
            if u.path == "/api/app/outreach/picks":  # Networking: today's outreach (networking.py)
                import networking
                return self.send(200, {"picks": networking.picks(), "log": networking.log()[:50]})
            if u.path == "/api/app/outreach/prompt":
                import networking
                return self.send(200, {"prompt": networking.daily_prompt()})
            if u.path == "/api/app/h1b":  # the employer's H-1B filing history (career-ops' local DOL index)
                import careerops
                return self.send(200, careerops.h1b(q.get("company", [""])[0][:200]))
        except ValueError as e:
            return self.send(400, {"error": str(e)})
        return self.send(404, {"error": "not found"})

    def app_post(self, u, body):
        """POST /api/app/...: actions from the main screens."""
        import webapp
        try:
            if u == "/api/app/jobs/save":
                return self.send(200, {"ok": webapp.save_job(str(body.get("id", "")), bool(body.get("saved", True)))})
            if u == "/api/app/jobs/pass":
                return self.send(200, {"ok": webapp.pass_job(str(body.get("id", "")))})
            if u == "/api/app/jobs/apply":  # tap Apply as often as you like: the jobs wait in the apply queue
                items = body.get("items") or [{"url": x} for x in (body.get("links") or [body.get("url", "")])]
                added, waiting = webapp.enqueue(items[:50], bool(body.get("practice")))
                if not added and not waiting:
                    return self.send(400, {"ok": False, "message": "Paste a job link that starts with http"})
                threading.Thread(target=run_queue, daemon=True).start()
                return self.send(200, {"ok": True, "message": f"Added to the apply queue ({waiting} waiting): it applies "
                                       "in the background, one batch at a time" if added else
                                       f"Already in the apply queue ({waiting} waiting)"})
            if u == "/api/app/queue/remove":
                webapp.unqueue(body.get("url") or None)
                return self.send(200, {"ok": True})
            if u == "/api/app/tracker/add":
                webapp.add_application(body.get("company"), body.get("title"), body.get("url", ""), body.get("date", ""),
                                       body.get("status", "Applied"))
                return self.send(200, {"ok": True, "message": "Added to your tracker"})
            if u == "/api/app/inbox/paste":
                m = webapp.paste_email(body.get("text", ""), bool(body.get("apply_status", True)))
                return self.send(200, {"ok": True, "message": m})
            if u == "/api/app/inbox/delete":
                return self.send(200, {"ok": webapp.delete_email(str(body.get("id", "")))})
            if u == "/api/app/outreach/teams":  # Claude reads today's postings for the hiring team
                import networking
                n = networking.find_teams()
                return self.send(200, {"ok": True, "message": f"Hiring team found for {n} role(s)" if n else "Every pick already has its team"})
            if u == "/api/app/outreach/mark":  # you contacted someone: the log keeps anyone from getting two messages
                import networking
                e = networking.mark(str(body.get("job", "")), str(body.get("person", "")), str(body.get("kind", "request"))[:20])
                return self.send(200, {"ok": True, "message": f"Logged: {e['person']}"})
            if u == "/api/app/outreach":
                return self.send(200, {"ok": True, **webapp.outreach(str(body.get("company", "")), str(body.get("title", "")))})
        except ValueError as e:
            return self.send(400, {"ok": False, "message": str(e)})
        return self.send(404, {"error": "not found"})

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/icon.png":  # not private; the home-screen icon
            s = parse_qs(u.query).get("s", ["180"])[0]
            return self.send(200, icon_bytes(int(s) if s.isdigit() else 180), "image/png")
        if u.path.startswith("/api/ext/"):
            return self.ext(u)
        if not self.gate():
            return
        if u.path in ("/setup", "/api/setup") and self.remote:  # your personal answers: this computer only
            return self.send(403, {"error": "Setup works on this computer only"})
        if u.path == "/" and not (ROOT / "answers.toml").exists() and not self.remote:  # a new install: the questionnaire
            self.send_response(302)
            self.send_header("Location", "/setup")
            self.end_headers()
            return
        if u.path == "/setup":
            return self.send(200, (ROOT / "setup.html").read_text(), "text/html")
        if u.path == "/api/setup":
            import setup_profile as SP
            vals = SP.current()
            return self.send(200, {"steps": SP.STEPS, "fields": SP.FIELDS, "values": vals, "status": SP.status(),
                                   "missing": SP.missing(vals)})
        if u.path == "/":  # every screen: Dashboard ... Profile, Activity and Settings
            return self.send(200, (ROOT / "app.html").read_text(), "text/html")
        if u.path == "/classic":  # the old page's address (bookmarks, the home-screen app): its screens are in app.html now
            self.send_response(302)
            self.send_header("Location", "/#activity")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if u.path.startswith("/api/app/"):
            return self.app_get(u)
        if u.path == "/manifest.webmanifest":
            return self.send(200, json.dumps(manifest(env_get("JH_DASHBOARD_KEY") if self.remote else "")),
                             "application/manifest+json")
        if u.path == "/api/state":
            return self.send(200, snapshot(local=not self.remote))
        if u.path == "/api/helper":
            return self.send(200, helper_status())
        if u.path == "/api/list":  # your top list, the job sites searched, today's applying
            import shortlist
            try:
                lst = json.loads((ROOT / "data" / "shortlist.json").read_text())
            except Exception:
                lst = {"jobs": []}
            try:
                src = json.loads((ROOT / "data" / "sources.json").read_text())
            except Exception:
                src = {}
            n, sent, left = shortlist.quota()
            import watch
            return self.send(200, {"list": lst, "sources": src, "on": shortlist.installed(), "settings": shortlist.settings(),
                                   "today": {"next": n, "sent": sent, "left": left}, "watch": watch.status()})
        if u.path == "/api/learned":  # answers learned from the applications you finished yourself
            import memory
            return self.send(200, [{k: e.get(k) for k in ("key", "q", "a", "company", "at", "specific", "corrected")}
                                   for e in memory.load()])
        if u.path == "/api/live":
            live_dir = ROOT / "data" / "live"
            try:
                st = json.loads((live_dir / "state.json").read_text())
            except Exception:
                st = {}
            fr = live_dir / "frame.jpg"
            st["frame"] = int(fr.stat().st_mtime * 1000) if fr.exists() else 0
            return self.send(200, st)
        if u.path == "/api/live.jpg":
            fr = ROOT / "data" / "live" / "frame.jpg"
            return self.send(200, fr.read_bytes(), "image/jpeg") if fr.exists() else self.send(404, {"error": "no frame"})
        if u.path == "/api/steps":
            folder = parse_qs(u.query).get("folder", [""])[0]
            d = (ROOT / "applications" / folder).resolve()
            if d.parent != (ROOT / "applications").resolve():
                return self.send(400, {"error": "bad folder"})
            try:
                steps = json.loads((d / "steps.json").read_text())
            except Exception:
                steps = []
            for st in steps:
                st["src"] = f"/files/applications/{folder}/steps/{st['img']}"
            import housekeeping
            extra = [(housekeeping.shot(d, "error") or "error.png", "Where it got stuck (full page)"),
                     (housekeeping.shot(d, "before_submit") or "before_submit.png", "Filled form (full page)"),
                     (housekeeping.shot(d, "after_submit") or "after_submit.png", "After Submit (full page)")]
            for name, cap in extra:
                if (d / name).exists() and not steps:
                    steps.append({"src": f"/files/applications/{folder}/{name}", "step": cap, "url": ""})
            return self.send(200, {"steps": steps})
        if u.path == "/api/applied":
            return self.send(200, applied_snapshot())
        if u.path == "/api/applied.csv":
            self.send_response(200)
            data = applied_csv().encode()
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="job-hunter-applications.csv"')
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if u.path == "/api/applied.xlsx":  # the Excel tracker, written fresh from the ledger
            import tracker
            p = tracker.build()
            if not p:
                return self.send(503, {"error": "The Excel tracker needs openpyxl: run  .venv/bin/pip install -r requirements.txt"})
            data = p.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
            self.send_header("Content-Disposition", 'attachment; filename="Job_Hunter_Tracker.xlsx"')
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if u.path == "/api/approval":  # batch approval: the numbered table of applications waiting for your OK
            import approval
            return self.send(200, {**approval.settings(), "waiting": approval.waiting(), "approved": len(approval.approved())})
        if u.path == "/api/formats":  # the resume-format trial and ranking
            import formats
            st = formats.settings()
            k, why = formats.pick(st)
            return self.send(200, {**st, "done": formats.trial_done(st), "in_trial": formats.in_trial(st),
                                   "ranking": formats.ranking(st), "next": formats.FORMATS.get(k, ""), "why": why})
        if u.path == "/api/handover":  # the newest handover note
            d = ROOT / "reports" / "handover"
            notes = sorted(d.glob("Handover_*.md")) if d.exists() else []
            return self.send(200, {"name": notes[-1].name if notes else "", "text": notes[-1].read_text() if notes else ""})
        if u.path == "/api/progress":
            since = int(parse_qs(u.query).get("since", ["0"])[0])
            return self.send(200, progress_snapshot(since))
        if u.path == "/api/log":
            off = int(parse_qs(u.query).get("offset", ["0"])[0])
            text = LOG.read_text(errors="replace") if LOG.exists() else ""
            return self.send(200, {"text": text[off:], "offset": len(text)})
        if u.path.startswith("/files/"):
            rel = unquote(u.path[len("/files/"):])
            p = (ROOT / rel).resolve()
            allowed = [(ROOT / "applications").resolve(), (ROOT / "reports").resolve()]
            if not any(str(p).startswith(str(a) + os.sep) for a in allowed) or not p.is_file():
                return self.send(404, {"error": "not found"})
            ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
            if p.suffix == ".md":
                ctype = "text/plain"
            return self.send(200, p.read_bytes(), ctype)
        return self.send(404, {"error": "not found"})

    def ext(self, u):
        """The Chrome extension (extension_api.py): this Mac only, and every request carries the dashboard key, since
        the answers and resumes it gets are yours (a website open in Chrome can reach 127.0.0.1 too)."""
        given = self.headers.get("X-JH-Key") or ""
        if self.remote or not given or not hmac.compare_digest(given, dashboard_key()):
            return self.send(403, {"error": "The extension isn't connected: paste the key from the dashboard "
                                            "(Chrome extension panel) into the extension's settings"})
        import extension_api as X
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if self.command == "GET" and u.path == "/api/ext/file":
                p = X.file_for(q.get("folder"), q.get("kind"))
                return self.send(200, p.read_bytes(), "application/pdf")
            if self.command != "POST":
                return self.send(404, {"error": "not found"})
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
            if u.path == "/api/ext/hello":
                return self.send(200, {"ok": True, "jobs": X.open_jobs()})
            if u.path == "/api/ext/plan":
                return self.send(200, X.plan(body.get("url", ""), body.get("folder"), body.get("frames") or [],
                                             bool(body.get("uploaded")), body.get("page", ""), bool(body.get("check"))))
            if u.path == "/api/ext/pick":
                return self.send(200, X.pick(body.get("folder"), body.get("label", ""), body.get("value", ""),
                                             body.get("alt", ""), body.get("options") or []))
            if u.path == "/api/ext/suggest":
                return self.send(200, X.suggest(body.get("folder"), body.get("questions") or []))
            if u.path == "/api/ext/prepare":
                return self.send(200, X.prepare(body.get("url", ""), body.get("title", ""), body.get("text", "")))
            if u.path == "/api/ext/allow_old":
                return self.send(200, X.allow_old(body.get("url", ""), body.get("folder")))
            if u.path == "/api/ext/quick":
                return self.send(200, X.quick(body.get("url", ""), body.get("title", ""), body.get("frames") or [],
                                              bool(body.get("uploaded"))))
            if u.path == "/api/ext/yc":
                return self.send(200, X.yc_note(body.get("url", ""), body.get("text", ""), body.get("shot", "")))
            if u.path == "/api/ext/report":
                return self.send(200, X.report(body.get("folder"), body))
            if u.path == "/api/ext/submitted":
                return self.send(200, X.submitted(body.get("folder"), body.get("frames") or [], body.get("text", ""),
                                                  body.get("filled") or []))
        except ValueError as e:
            return self.send(400, {"error": str(e)})
        except Exception as e:
            return self.send(500, {"error": f"Job Hunter hit a problem ({type(e).__name__}: {str(e)[:160]})"})
        return self.send(404, {"error": "not found"})

    def do_POST(self):
        if urlparse(self.path).path.startswith("/api/ext/"):
            return self.ext(urlparse(self.path))
        if self.headers.get("X-Job-Hunter") != "1":  # blocks other websites from posting here
            return self.send(403, {"error": "forbidden"})
        if not self.gate():
            return
        n = int(self.headers.get("Content-Length") or 0)
        if urlparse(self.path).path.startswith("/api/setup") and self.remote:
            return self.send(403, {"error": "Setup works on this computer only"})
        if urlparse(self.path).path == "/api/setup/resume":  # your resume for the skill, sent as the raw file
            import setup_profile as SP
            name = unquote(parse_qs(urlparse(self.path).query).get("name", [""])[0])
            if n > 5_000_000:
                return self.send(400, {"ok": False, "message": "That file is over 5 MB"})
            try:
                path = SP.store_resume(name, self.rfile.read(n))
            except Exception as e:
                return self.send(400, {"ok": False, "message": str(e)[:200] if isinstance(e, ValueError) else
                                       f"Couldn't read that file ({type(e).__name__})"})
            return self.send(200, {"ok": True, "chars": len(Path(path).read_text())})
        if urlparse(self.path).path == "/api/upload":  # a spreadsheet of jobs, sent as the raw file
            name = re.sub(r"[^\w.-]+", "_", unquote(parse_qs(urlparse(self.path).query).get("name", [""])[0]))[-80:].lstrip("._")
            if not name.lower().endswith((".xlsx", ".csv")):
                return self.send(400, {"error": "Use an .xlsx or .csv file (in Numbers or Excel: File → Export)"})
            if n > 5_000_000:
                return self.send(400, {"error": "That file is over 5 MB"})
            d = ROOT / "data" / "import"
            d.mkdir(parents=True, exist_ok=True)
            f = d / f"{datetime.now():%Y%m%d-%H%M%S}-{name}"
            f.write_bytes(self.rfile.read(n))
            return self.send(200, {"ok": True, "file": str(f.relative_to(ROOT)), "name": name})
        if urlparse(self.path).path == "/api/app/tracker/import":  # a tracker CSV (Tsenta's export), sent as the raw file
            if n > 5_000_000:
                return self.send(400, {"ok": False, "message": "That file is over 5 MB"})
            import webapp
            try:
                added, skipped = webapp.import_tracker_csv(self.rfile.read(n))
            except Exception as e:
                return self.send(400, {"ok": False, "message": f"Couldn't read that CSV ({type(e).__name__}: {str(e)[:120]})"})
            return self.send(200, {"ok": True, "message": f"Added {added} application(s); {skipped} were already in your tracker"})
        body = json.loads(self.rfile.read(n) or b"{}")
        u = urlparse(self.path).path
        if u.startswith("/api/app/"):
            return self.app_post(u, body)
        if u == "/api/run":
            name = body.get("task")
            if name not in TASKS:
                return self.send(400, {"error": "unknown task"})
            args = []
            if name == "finish":
                waiting = {j["folder"] for j in code_jobs()[0]}
                # Try again: any application that needs you (and isn't sent or skipped) can be finished too
                retry = {r["folder"] for r in status.collect() if r["status"] == "Needs you"}
                args = [f for f in (body.get("folders") or []) if f in waiting | retry]
                if (not waiting and not args) or (body.get("folders") and not args):
                    return self.send(400, {"ok": False, "message": "Nothing is waiting for you"})
            if name == "careerops":  # Find jobs: career-ops' list of companies, or every company (slow)
                try:
                    days = max(1, min(30, int(body.get("days", 7))))
                except (TypeError, ValueError):
                    return self.send(400, {"ok": False, "message": "Posted in the last how many days? 1 to 30"})
                args = ["--everywhere", "--days", str(days)] if body.get("everywhere") else []
            if name == "listapply":
                try:
                    args = [str(max(1, min(80, int(body.get("count", 5)))))]
                except (TypeError, ValueError):
                    return self.send(400, {"ok": False, "message": "How many? A number from 1 to 80"})
            ok, msg = start_task(name, args)
            return self.send(200 if ok else 409, {"ok": ok, "message": msg})
        if u == "/api/list/remove":  # take a job off your top list
            import shortlist
            pool = shortlist.load()
            if body.get("id") in pool:
                pool[body["id"]]["removed"] = True
                shortlist.save(pool)
                shortlist.write_list(pool)
            return self.send(200, {"ok": True})
        if u == "/api/list/schedule":  # apply times on / off
            import shortlist
            try:
                msg = shortlist.install() if body.get("on") else shortlist.remove()
            except Exception as e:
                return self.send(400, {"ok": False, "message": str(e)})
            return self.send(200, {"ok": True, "message": msg})
        if u == "/api/watch":  # new internship alerts on / off (the hourly check)
            import watch
            try:
                msg = watch.install() if body.get("on") else watch.remove()
            except Exception as e:
                return self.send(400, {"ok": False, "message": str(e)})
            return self.send(200, {"ok": True, "message": msg})
        if u == "/api/parked":  # act on an application that's open in the browser, waiting for you
            import auto_apply
            names = {x["folder"] for x in parked()}
            act = body.get("action")
            if act == "close":
                payload = {"action": "close"}
            elif body.get("folder") in names and act in ("front", "code", "resend", "submitted", "skip"):
                payload = {"folder": body["folder"], "action": act}
                if act == "code":
                    code = auto_apply.clean_code(body.get("code"))
                    if not code:
                        return self.send(400, {"ok": False, "message": "A code is 4 to 12 letters or digits"})
                    payload["code"] = code
            else:
                return self.send(409, {"ok": False, "message": "That application isn't open and waiting any more"})
            f = ROOT / "data" / "parked_in.json"
            f.write_text(json.dumps(payload))
            os.chmod(f, 0o600)
            return self.send(200, {"ok": True})
        if u == "/api/rerun":  # Run it again: the last thing started from the dashboard
            try:
                last = json.loads((ROOT / "data" / "last_task.json").read_text())
            except Exception:
                return self.send(400, {"ok": False, "message": "Nothing to run again"})
            if last.get("task") not in TASKS:
                return self.send(400, {"ok": False, "message": "Nothing to run again"})
            ok, msg = start_task(last["task"], last.get("args", []))
            return self.send(200 if ok else 409, {"ok": ok, "message": msg})
        if u == "/api/stop":
            return self.send(200, {"ok": stop_task()})
        if u == "/api/review":  # you checked the answers Claude wrote: send it (with your changes), or skip it
            import auto_apply
            import memory
            folder = str(body.get("folder", ""))
            f = ROOT / "applications" / folder
            if not folder or f.resolve().parent != (ROOT / "applications").resolve() or not (f / "claude_review.json").exists():
                return self.send(404, {"ok": False, "message": "That application isn't waiting for a check any more"})
            rev = json.loads((f / "claude_review.json").read_text())
            if body.get("action") == "skip":
                rev["approved"] = "skipped"
                (f / "claude_review.json").write_text(json.dumps(rev, indent=1, ensure_ascii=False))
                if folder in {x["folder"] for x in parked()}:
                    (ROOT / "data" / "parked_in.json").write_text(json.dumps({"folder": folder, "action": "skip"}))
                else:
                    (f / "skipped.flag").write_text("skipped by you after checking Claude's answers")
                return self.send(200, {"ok": True, "message": "Skipped"})
            mine = {str(x.get("q", "")): str(x.get("a", ""))[:3000] for x in body.get("answers") or []}
            was = {x["q"]: x["a"] for x in rev.get("answers", [])}
            mine = {q: a for q, a in mine.items() if q in was}  # only the questions Claude answered for this job
            edits = {q: a for q, a in mine.items() if a.strip() != was[q].strip()}
            try:
                job = json.loads((f / "job.json").read_text())
            except Exception:
                job = {}
            memory.learn({q: {"a": a, "type": "text"} for q, a in mine.items() if a.strip()}, {}, job)  # now your answers
            auto_apply.count_review()
            rev.update(approved=datetime.now().isoformat(timespec="minutes"), answers=[{"q": q, "a": a} for q, a in mine.items()],
                       changed=list(edits))
            (f / "claude_review.json").write_text(json.dumps(rev, indent=1, ensure_ascii=False))
            if folder in {x["folder"] for x in parked()}:  # still open in the browser: your changes go in, then Submit
                pin = ROOT / "data" / "parked_in.json"
                pin.write_text(json.dumps({"folder": folder, "action": "send", "edits": edits}))
                os.chmod(pin, 0o600)
                return self.send(200, {"ok": True, "message": "Sending it with your answers"})
            ok, msg = start_task("finish", [folder])  # the tab is gone: fill it again (your answers now come first) and send
            return self.send(200 if ok else 409, {"ok": ok, "message": "Sending it with your answers" if ok else msg})
        if u == "/api/response":  # what came back for an application: Interview / Offer / Rejected / No reply
            try:
                e = ledger.set_response(str(body.get("key", "")), str(body.get("response", "")))
            except ValueError as err:
                return self.send(400, {"ok": False, "message": str(err)})
            return self.send(200 if e else 404, {"ok": bool(e)})
        if u == "/api/setup":  # the setup questionnaire: answers.toml + config.toml
            import setup_profile as SP
            try:
                return self.send(200, SP.save(body.get("values") or {}))
            except Exception as e:
                return self.send(400, {"ok": False, "message": f"Couldn't save: {type(e).__name__}: {str(e)[:160]}"})
        if u == "/api/followup":  # Done (you followed up) / Snooze (remind again in a week) / Reset
            try:
                e = ledger.set_follow_up(str(body.get("key", "")), str(body.get("action", "")))
            except ValueError as err:
                return self.send(400, {"ok": False, "message": str(err)})
            return self.send(200 if e else 404, {"ok": bool(e)})
        if u == "/api/approval":  # your OK (or no) for applications in the numbered table; only you can give it
            import approval
            folders = [str(f) for f in (body.get("folders") or [])][:200]
            if body.get("action") == "decline":
                return self.send(200, {"ok": True, "message": f"Said no to {approval.decline(folders)}: they won't be sent"})
            if body.get("action") != "approve":
                return self.send(400, {"ok": False, "message": "approve or decline"})
            n = approval.approve(folders)
            if not n:
                return self.send(400, {"ok": False, "message": "Pick at least one application from the table"})
            if body.get("now") or not approval.batch():  # your Apply/OK: into the apply queue, sent as soon as nothing else runs
                send_approved()
                return self.send(200, {"ok": True, "message": f"Applying to {n}: follow them on the Dashboard, under Currently applying"})
            return self.send(200, {"ok": True, "message": f"Approved {n}: they go at the next apply time or nightly run"})
        if u == "/api/handover":  # write a handover note now
            import handover
            p = handover.write(notify_phone=False)
            return self.send(200, {"ok": True, "name": p.name, "text": p.read_text()})
        if u == "/api/teach":  # an application you finished, pasted: learn your answers from it
            import memory
            text = str(body.get("text", ""))[:60000]
            if len(text.strip()) < 20:
                return self.send(400, {"ok": False, "message": "Paste the application's review page (its questions and your answers)"})
            n, conflicts, kept = memory.teach(text, str(body.get("company", ""))[:120], str(body.get("title", ""))[:160])
            return self.send(200, {"ok": True, "learned": n, "kept": len(kept), "conflicts": conflicts,
                                   "read": len(memory.from_text(text))})
        if u == "/api/answers/set":  # "Use this from now on": one answer in answers.toml
            import memory
            try:
                memory.set_answer(str(body.get("key", "")), str(body.get("value", "")))
            except Exception as e:
                return self.send(400, {"ok": False, "message": str(e)})
            return self.send(200, {"ok": True})
        if u == "/api/learned/forget":
            import memory
            return self.send(200, {"ok": memory.forget(str(body.get("key", "")))})
        if u == "/api/settings":
            k, v = body.get("key"), body.get("value")
            if k not in SETTINGS:
                return self.send(400, {"error": "unknown setting"})
            section, key, kind, allowed = SETTINGS[k]
            try:
                if kind == "bool":
                    v = v in (True, "true", "1", 1, "on")
                elif kind == "int":
                    v = int(v)
                    if not allowed[0] <= v <= allowed[1]:
                        raise ValueError(f"must be between {allowed[0]} and {allowed[1]}")
                elif kind == "times":  # "10:00, 16:00, 21:00" -> ["10:00", "16:00", "21:00"]
                    v = [t.strip() for t in re.split(r"[,\s]+", str(v)) if t.strip()]
                    v = [f"{int(t.split(':')[0]):02d}:{t.split(':')[1]}" for t in v
                         if re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d", t)] if v else []
                    if not v or len(v) > 12:
                        raise ValueError("write 1 to 12 times like 10:00, 16:00, 21:00")
                elif kind == "date":  # "2027-05-27", or "" for off
                    v = str(v or "").strip()
                    if v:
                        datetime.strptime(v, "%Y-%m-%d")
                elif v not in allowed:
                    raise ValueError(f"must be one of {', '.join(allowed)}")
                set_config(section, key, v)
            except Exception as e:
                return self.send(400, {"error": str(e)})
            return self.send(200, {"ok": True})
        if u == "/api/schedule":
            try:
                ok, out = schedule(body.get("action", "on"), int(body.get("night", 1)), int(body.get("morning", 7)))
            except Exception as e:
                ok, out = False, str(e)
            return self.send(200 if ok else 500, {"ok": ok, "output": out})
        if u == "/api/apikey":
            key = (body.get("key") or "").strip()
            if key and not re.fullmatch(r"sk-ant-[A-Za-z0-9_\-]{20,}", key):
                return self.send(400, {"error": "That doesn't look like an Anthropic API key (it starts with sk-ant-)"})
            env_set("ANTHROPIC_API_KEY", key)
            return self.send(200, {"ok": True, **helper_status()})
        if u == "/api/apikey/test":
            ok, msg = test_key()
            return self.send(200 if ok else 400, {"ok": ok, "message": msg})
        if u == "/api/tonight/clear":
            (ROOT / "data" / "tonight.json").unlink(missing_ok=True)
            return self.send(200, {"ok": True})
        if u == "/api/plan":  # a request in your own words: show what it understood before anything starts
            import import_jobs
            text = (body.get("text") or "").strip()
            if not text:
                return self.send(400, {"ok": False, "message": "Type what you'd like it to do, or paste a link"})
            return self.send(200, {"ok": True, "plan": import_jobs.parse_request(text, config())})
        if u in ("/api/import", "/api/tonight"):
            links = [l.strip() for l in re.split(r"[\s,]+", body.get("links") or "") if l.strip().startswith("http")]
            d = (ROOT / "data" / "import").resolve()
            files = [f for f in (body.get("files") or []) if (ROOT / f).resolve().parent == d and (ROOT / f).is_file()]
            plan = None
            if body.get("plan"):  # re-read from your words, never taken as-is from the page
                import import_jobs
                plan = import_jobs.parse_request(str(body["plan"].get("text", "")), config())
            if not links and not files and not plan:
                return self.send(400, {"ok": False, "message": "Paste a job link (or a Google Sheets link), add a spreadsheet, or type a request"})
            if u == "/api/tonight" or (plan and plan["tonight"] and not body.get("now")):
                (ROOT / "data" / "tonight.json").write_text(json.dumps({
                    "links": links[:300], "files": [str(ROOT / f) for f in files], "plan": plan,
                    "saved": datetime.now().isoformat(timespec="minutes")}))
                return self.send(200, {"ok": True, "tonight": True})
            if plan:
                d.mkdir(parents=True, exist_ok=True)
                req = d / f"request-{datetime.now():%Y%m%d-%H%M%S}.json"
                req.write_text(json.dumps({"plan": plan}))
                args = ["--request", str(req)] + (["--watch"] if body.get("watch") else []) + (["--practice"] if body.get("practice") else [])
                ok, msg = start_task("import", args)
                return self.send(200 if ok else 409, {"ok": ok, "message": msg})
            d.mkdir(parents=True, exist_ok=True)
            req = d / f"request-{datetime.now():%Y%m%d-%H%M%S}.json"
            req.write_text(json.dumps({"links": links[:300], "files": [str(ROOT / f) for f in files]}))
            args = ["--request", str(req)] + (["--watch"] if body.get("watch") else []) + (["--practice"] if body.get("practice") else [])
            ok, msg = start_task("import", args)
            return self.send(200 if ok else 409, {"ok": ok, "message": msg})
        if u == "/api/handoff":
            h = handoff()
            allowed = ("submitted", "skip") + (("go",) if h and h.get("kind") == "review" else ())
            if not h or h.get("folder") != body.get("folder") or body.get("action") not in allowed:
                return self.send(409, {"ok": False, "message": "Nothing is waiting for you right now"})
            f = ROOT / "data" / "handoff_in.json"
            f.write_text(json.dumps({"folder": h["folder"], "action": body["action"]}))
            return self.send(200, {"ok": True})
        if u == "/api/code":
            import auto_apply
            folder = body.get("folder", "")
            _, waiting = code_jobs()
            if not waiting or waiting.get("folder") != folder:
                return self.send(409, {"ok": False, "message": "That application isn't waiting for a code any more"})
            if body.get("skip"):
                payload = {"folder": folder, "skip": True}
            else:
                code = auto_apply.clean_code(body.get("code"))
                if not code:
                    return self.send(400, {"ok": False, "message": "A code is 4 to 12 letters or digits"})
                payload = {"folder": folder, "code": code}
            f = ROOT / "data" / "code_in.json"
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload))
            os.chmod(tmp, 0o600)
            os.replace(tmp, f)
            return self.send(200, {"ok": True})
        if u == "/api/phone/test":
            notify.mac("Job Hunter", "Test notification on this Mac")
            ok, msg = notify.phone("Phone alerts work. Tap this to open your dashboard.", "Job Hunter test", path="/")
            return self.send(200 if ok else 500, {"ok": ok, "message": msg})
        if u == "/api/phone/newtopic":  # if the topic name ever got out
            env_set("JH_NTFY_TOPIC", "jobhunter-" + secrets.token_hex(12))
            return self.send(200, {"ok": True})
        if u == "/api/chrome":  # Open in Chrome: finish it in your own browser with the extension (no bot flags)
            folder = (ROOT / "applications" / body.get("folder", "")).resolve()
            if self.remote or folder.parent != (ROOT / "applications").resolve() or not (folder / "job.json").exists():
                return self.send(400, {"error": "Open in Chrome works on this Mac only"})
            j = json.loads((folder / "job.json").read_text())
            link = j.get("apply_url") or j.get("url") or ""
            if not re.match(r"https?://", link):
                return self.send(400, {"error": "This job has no web link"})
            import platforms
            if not platforms.open_in_chrome(link):
                return self.send(500, {"error": "Couldn't open Chrome. Is Google Chrome installed?"})
            return self.send(200, {"ok": True})
        if u == "/api/skip":
            folder = (ROOT / "applications" / body.get("folder", "")).resolve()
            if folder.parent != (ROOT / "applications").resolve() or not folder.is_dir():
                return self.send(400, {"error": "bad folder"})
            (folder / "skipped.flag").write_text("skipped from dashboard")
            return self.send(200, {"ok": True})
        return self.send(404, {"error": "not found"})


def main():
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    threading.Thread(target=remote_loop, daemon=True).start()
    threading.Thread(target=awake_loop, daemon=True).start()
    threading.Thread(target=queue_loop, daemon=True).start()
    threading.Thread(target=actions_loop, daemon=True).start()
    url = f"http://127.0.0.1:{PORT}"
    print(f"Job Hunter dashboard: {url}   (Ctrl+C to stop)")
    if "--no-browser" not in sys.argv:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
