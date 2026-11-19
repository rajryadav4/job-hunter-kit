#!/usr/bin/env python3
"""
Shared progress for every run (scheduled, dashboard or terminal), read live by the dashboard.

  data/run.json        the current/last run: stage states, counts, what it's doing right now
  data/activity.jsonl  timestamped feed of everything that happened in this run
  logs/runs/<id>.jsonl previous runs' feeds

CLI (used by run.sh):  python progress.py start [trigger]   |   python progress.py end [ok|error]
"""
import json
import os
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
RUN = DATA / "run.json"
FEED = DATA / "activity.jsonl"
HISTORY = ROOT / "logs" / "runs"
STAGES = ["find", "tailor", "apply", "report"]
STALE_SECONDS = 15 * 60   # a "running" run with no update for this long is treated as stopped


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _write(d):
    DATA.mkdir(exist_ok=True)
    d["updated"] = _now()
    # a temporary file of its own: two resumes tailored at the same time both report progress
    tmp = RUN.with_name(f"run.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(d, indent=1))
    os.replace(tmp, RUN)


def load():
    try:
        return json.loads(RUN.read_text())
    except Exception:
        return {}


def is_active(d=None):
    d = d if d is not None else load()
    if d.get("status") != "running":
        return False
    try:
        age = time.time() - datetime.fromisoformat(d["updated"]).timestamp()
    except Exception:
        return False
    return age < STALE_SECONDS


def start_run(trigger="manual", pid=None):
    """Begin a new run (archiving the previous run's feed). pid: the process doing the run, so the dashboard
    can tell if it stopped without finishing."""
    old = load()
    if old.get("id") and FEED.exists():
        HISTORY.mkdir(parents=True, exist_ok=True)
        os.replace(FEED, HISTORY / f"{old['id']}.jsonl")
    rid = datetime.now().strftime("%Y%m%d-%H%M%S")
    _write({"id": rid, "trigger": trigger, "started": _now(), "finished": None, "status": "running",
            "stages": {s: {"status": "pending"} for s in STAGES},
            "counts": {}, "current": {}, "selection": {}, "pid": pid or os.getpid()})
    event("run", f"Run started ({trigger})")
    return rid


def ensure_run(trigger=None):
    """Join the active run, or start one (scripts run on their own from the terminal)."""
    if not is_active():
        start_run(trigger or os.environ.get("JH_TRIGGER", "terminal"))


def end_run(status="ok"):
    d = load()
    if not d:
        return
    for s in d.get("stages", {}).values():
        if s.get("status") == "running":
            s["status"] = "stopped" if status != "ok" else "done"
    d.update(status={"ok": "finished", "stopped": "stopped"}.get(status, "error"), finished=_now(), current={})
    _write(d)
    event("run", {"ok": "Run finished", "stopped": "Run stopped (nothing more was sent)"}.get(status, "Run ended with an error"),
          level={"ok": "ok", "stopped": "warn"}.get(status, "error"))


def stage(name, status, summary=None):
    d = load() or {}
    d.setdefault("stages", {}).setdefault(name, {})
    st = d["stages"][name]
    st["status"] = status
    if status == "running":
        st["started"] = _now()
        d["stage"] = name
    if status in ("done", "error"):
        st["finished"] = _now()
    if summary is not None:
        st["summary"] = summary
    _write(d)


def current(**fields):
    """What it's doing right now, e.g. current(job='SWE Intern @ Figma', step='Writing cover letter', n=3, of=20)."""
    d = load() or {}
    d["current"] = {**fields, "since": d.get("current", {}).get("since") if fields.get("job") == d.get("current", {}).get("job") else _now()}
    _write(d)


def heartbeat():
    d = load()
    if d:
        _write(d)


def count(key, n=1):
    d = load() or {}
    d.setdefault("counts", {})[key] = d["counts"].get(key, 0) + n
    _write(d)


def set_counts(**kv):
    d = load() or {}
    d.setdefault("counts", {}).update(kv)
    _write(d)


def set_field(key, value):
    d = load() or {}
    d[key] = value
    _write(d)


def event(stage_name, msg, level="info", **data):
    """level: info | ok | warn | error"""
    DATA.mkdir(exist_ok=True)
    with open(FEED, "a") as fh:
        fh.write(json.dumps({"t": _now(), "stage": stage_name, "msg": msg, "level": level, **data}) + "\n")


def feed(since=0):
    if not FEED.exists():
        return [], 0
    lines = FEED.read_text(errors="replace").splitlines()
    out = []
    for line in lines[since:]:
        try:
            out.append(json.loads(line))
        except Exception:
            pass
    return out, len(lines)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "start":  # from run.sh: the run is that shell script
        start_run(sys.argv[2] if len(sys.argv) > 2 else os.environ.get("JH_TRIGGER", "terminal"), pid=os.getppid())
    elif cmd == "end":
        end_run(sys.argv[2] if len(sys.argv) > 2 else "ok")
    else:
        print(__doc__)
