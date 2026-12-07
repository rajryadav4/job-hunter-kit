#!/usr/bin/env python3
"""
Batch approval ([approval] mode = "batch" in config.toml): prepared applications wait in a numbered table on the
dashboard ("Waiting for your OK"), and only the ones you approve there are sent. Nothing on a web page or in a job
posting can approve anything: only your taps on the dashboard (this Mac, or your phone with the secret link).

mode = "auto" (the default) applies by itself as before.

    python approval.py            print the table
"""
import json
import re
import tomllib
from datetime import datetime
from pathlib import Path

import ledger

ROOT = Path(__file__).resolve().parent
APPS = ROOT / "applications"
FLAG = "approved.flag"
HOLD = "hold.flag"  # a new internship's resume, prepared the moment it was posted, waiting for your Apply tap (watch.py)


def settings(c=None):
    try:
        c = c or tomllib.loads((ROOT / "config.toml").read_text())
    except Exception:
        c = {}
    a = c.get("approval", {})
    mode = a.get("mode", "auto")
    return {"mode": mode if mode in ("auto", "batch") else "auto", "batch_size": max(1, int(a.get("batch_size", 8)))}


def batch(c=None):
    return settings(c)["mode"] == "batch"


def is_approved(folder):
    return (Path(folder) / FLAG).exists()


def is_held(folder):
    """Waiting for your OK whatever the mode: a new internship prepared by the hourly check."""
    return (Path(folder) / HOLD).exists() and not is_approved(folder)


def unheld(folders):
    """These folders without the ones held for your OK (what an unattended run may send)."""
    return [f for f in folders if not is_held(f)]


def hold(folder, why="new internship: prepared, waiting for your Apply tap"):
    (Path(folder) / HOLD).write_text(f"{datetime.now().isoformat(timespec='seconds')} {why}\n")


def _load(p):
    try:
        return json.loads(p.read_text())
    except Exception:
        return {}


def _open(f):
    """Tailored, eligible, and not sent, skipped or waiting on you for something else."""
    return (f / "manifest.json").exists() and not any((f / x).exists() for x in (
        "submitted.flag", "skipped.flag", "needs_you.flag", "code.flag")) and _load(f / "manifest.json").get("eligibility") != "blocked"


def waiting(c=None):
    """The table: prepared applications waiting for your OK, numbered from 1, oldest first. In auto mode only the new
    internships the hourly check held for you (hold.flag)."""
    every = batch(c)
    out = []
    for f in APPS.glob("*"):
        if not f.is_dir() or not _open(f) or is_approved(f) or not (every or (f / HOLD).exists()):
            continue
        j, m = _load(f / "job.json"), _load(f / "manifest.json")
        if ledger.has_applied(j.get("company"), j.get("title"), j.get("url")):
            continue
        out.append({"folder": f.name, "title": j.get("title", ""), "company": j.get("company", ""), "url": j.get("url", ""),
                    "location": j.get("location", ""), "fit": m.get("fit"), "score": j.get("score"),
                    "ats": m.get("ats_after"), "site": ledger.ats_of(j.get("apply_url") or "") or ledger.ats_of(j.get("url", ""))
                    or j.get("source", ""), "cover_letter": bool(m.get("cover_letter_pdf")),
                    "resume": f"applications/{f.name}/{m['resume_pdf']}" if m.get("resume_pdf") else "",
                    "posted": j.get("posted"), "new": (f / HOLD).exists(), "since": datetime.fromtimestamp((f / "manifest.json").stat().st_mtime)
                    .astimezone().isoformat(timespec="minutes")})
    out.sort(key=lambda r: (r["since"], r["folder"]))
    for i, r in enumerate(out, 1):
        r["n"] = i
    return out


def approved(c=None):
    """Folders you approved that haven't been sent yet, in the order you approved them."""
    out = [f for f in APPS.glob("*") if f.is_dir() and is_approved(f) and _open(f)]
    return sorted(out, key=lambda f: (f / FLAG).stat().st_mtime)


def parse_numbers(text, top):
    """"1, 3-5 7" -> [1, 3, 4, 5, 7] (only numbers from 1 to top); "all" -> every number; "none" or "" -> []."""
    t = (text or "").strip().lower()
    if t in ("all", "every", "everything"):
        return list(range(1, top + 1))
    got = []
    for m in re.finditer(r"(\d+)\s*(?:-|–|to)\s*(\d+)|(\d+)", t):
        lo, hi = sorted((int(m.group(1) or m.group(3)), int(m.group(2) or m.group(3))))
        got += [n for n in range(max(lo, 1), min(hi, top) + 1) if n not in got]
    return got


def _ok(name):
    f = (APPS / name).resolve()
    return f if f.parent == APPS.resolve() and f.is_dir() and _open(f) else None


def approve(folders, by="you on the dashboard"):
    """Mark these folders approved. Returns how many."""
    n = 0
    for name in folders or []:
        f = _ok(str(name))
        if f:
            (f / FLAG).write_text(f"{datetime.now().isoformat(timespec='seconds')} approved by {by}\n")
            n += 1
    return n


QUEUED = "queued.flag"  # sent to the apply queue once (so an approval is never lost, and never queued twice)


def to_send(c=None):
    """Approved, not sent, and never handed to the apply queue: what the dashboard queues right away."""
    return [f for f in approved(c) if not (f / QUEUED).exists()]


def queue_items(folders):
    """The apply queue's items for these folders (the job's link, title and company),
    marking each as queued. The queue reuses the resume that's already there."""
    out = []
    for f in folders:
        f = Path(f)
        j, m = _load(f / "job.json"), _load(f / "manifest.json")
        url = j.get("apply_url") or j.get("url")
        if not url:
            continue
        out.append({"url": url, "title": j.get("title", ""), "company": j.get("company", "")})
        (f / QUEUED).write_text(datetime.now().isoformat(timespec="seconds") + "\n")
    return out


def decline(folders):
    """You said no: these are skipped and never sent. Returns how many."""
    n = 0
    for name in folders or []:
        f = _ok(str(name))
        if f:
            (f / FLAG).unlink(missing_ok=True)
            (f / "skipped.flag").write_text("you said no on the approval table")
            n += 1
    return n


class Approved(list):
    """The approved folders, for auto_apply.run at an apply time or the nightly run: they follow your apply mode and
    daily limit like any scheduled application."""
    scheduled = True

    def __init__(self, folders, cap=0):
        super().__init__(folders)
        self.cap = cap


if __name__ == "__main__":
    rows = waiting()
    if not batch():
        print('[approval] mode is "auto": applications are sent by themselves.')
    for r in rows:
        print(f"{r['n']:>3}. {r['title']} @ {r['company']}  fit {r['fit']}  ATS {r['ats']}  {r['site']}  "
              f"cover letter {'Y' if r['cover_letter'] else 'N'}")
    print(f"{len(rows)} waiting for your OK, {len(approved())} approved and not sent yet")
