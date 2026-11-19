#!/usr/bin/env python3
"""
Resume formats (Jake's, Trevor, Amazon): a trial, then the best one by default.

[resume_formats] choose in config.toml:
  "auto"    the first `trial_runs` tailored resumes rotate the formats (the one used least so far goes next), so each is
            tried; after that the formats are ranked and the best one is named in every tailoring prompt. The ranking
            goes by interviews once enough replies are in (min_replies per format), else by average ATS score.
  "claude"  the resume skill picks the format itself for every job (as before the trial)
  "jake" | "trevor" | "amazon"   always that format
A posting that explicitly asks for a one-page resume never gets Jake's: the skill uses Trevor (or Amazon) instead.

    python formats.py     print the ranking
"""
import json
import threading
import tomllib
from datetime import datetime
from pathlib import Path

import ledger

ROOT = Path(__file__).resolve().parent
APPS = ROOT / "applications"
TRIAL = ROOT / "data" / "format_trial.json"
FORMATS = {"jake": "Jake's", "trevor": "Trevor", "amazon": "Amazon"}
_LOCK = threading.Lock()  # resumes prepared two at a time: one trial pick at a time


def key(name):
    """"Jake's" / "Trevor (one page asked)" / "amazon" -> "jake" / "trevor" / "amazon", else ""."""
    n = (name or "").lower()
    return next((k for k in FORMATS if k in n), "")


def settings(c=None):
    try:
        c = c or tomllib.loads((ROOT / "config.toml").read_text())
    except Exception:
        c = {}
    f = c.get("resume_formats", {})
    choose = str(f.get("choose", "auto")).lower()
    return {"choose": choose if choose in ("auto", "claude", *FORMATS) else "auto",
            "trial_runs": max(0, int(f.get("trial_runs", 10))), "min_replies": max(1, int(f.get("min_replies", 5))),
            "formats": [k for k in (f.get("formats") or list(FORMATS)) if k in FORMATS] or list(FORMATS)}


def _load(p, default):
    try:
        return json.loads(p.read_text())
    except Exception:
        return default


def trial_state():
    """{"started": iso, "assigned": {folder: format key}}: the resumes the trial asked for."""
    return _load(TRIAL, {"started": "", "assigned": {}})


def _used():
    """{folder: format key actually used} for every tailored, eligible resume (from manifest.json)."""
    out = {}
    for mf in APPS.glob("*/manifest.json"):
        m = _load(mf, {})
        if m.get("eligibility") != "blocked" and m.get("resume_pdf") and key(m.get("format")):
            out[mf.parent.name] = key(m.get("format"))
    return out


def trial_done(st=None, used=None):
    """How many trial resumes are finished (the format asked for, or the one-page swap the skill made)."""
    used = _used() if used is None else used
    return sum(1 for f in trial_state()["assigned"] if f in used)


def in_trial(st=None):
    st = st or settings()
    return st["choose"] == "auto" and trial_done(st) < st["trial_runs"]


def ranking(st=None, entries=None):
    """Every format with its numbers, best first: resumes made, average ATS, applications sent, replies, interviews,
    and "by" = what decided the order ("interviews" once every ranked format has min_replies replies, else "ATS")."""
    st = st or settings()
    used = _used()
    entries = entries if entries is not None else ledger.load()
    rows = {k: {"key": k, "name": FORMATS[k], "resumes": 0, "ats": [], "sent": 0, "replies": 0, "interviews": 0,
                "trial": 0} for k in st["formats"]}
    assigned = trial_state()["assigned"]
    for folder, k in used.items():
        if k in rows:
            rows[k]["resumes"] += 1
            rows[k]["trial"] += folder in assigned
            ats = _load(APPS / folder / "manifest.json", {}).get("ats_after")
            if isinstance(ats, (int, float)):
                rows[k]["ats"].append(float(ats))
    for e in entries:
        k = key(e.get("format")) or used.get(e.get("folder", ""), "")
        if k in rows:
            rows[k]["sent"] += 1
            rows[k]["replies"] += e.get("response") in ("interview", "offer", "rejected")
            rows[k]["interviews"] += e.get("response") in ("interview", "offer")
    out = []
    for r in rows.values():
        r["avg_ats"] = round(sum(r["ats"]) / len(r["ats"]), 1) if r["ats"] else None
        r["interview_rate"] = round(r["interviews"] / r["sent"], 3) if r["sent"] else None
        del r["ats"]
        out.append(r)
    tried = [r for r in out if r["resumes"]]
    by_replies = len(tried) > 1 and all(r["replies"] >= st["min_replies"] for r in tried)
    out.sort(key=lambda r: (r["resumes"] > 0, (r["interview_rate"] or 0) if by_replies else 0, r["avg_ats"] or 0, r["sent"]),
             reverse=True)
    for r in out:
        r["by"] = "interviews" if by_replies else "ATS"
    return out


def best(st=None):
    """The format to use after the trial ("jake" / "trevor" / "amazon"), or "" when none has been tried yet."""
    r = [x for x in ranking(st) if x["resumes"]]
    return r[0]["key"] if r else ""


def pick(st=None):
    """(format key or "", why) for the next tailoring. "" = let the skill choose."""
    st = st or settings()
    if st["choose"] == "claude":
        return "", ""
    if st["choose"] in FORMATS:
        return st["choose"], "your choice in config.toml"
    if in_trial(st):
        used, assigned = _used(), trial_state()["assigned"]
        n = {k: sum(1 for f, kk in used.items() if f in assigned and kk == k) for k in st["formats"]}
        for f, k in assigned.items():  # asked for and still being tailored count too (not ones that ended)
            if f not in used and k in n and not (APPS / f / "manifest.json").exists():
                n[k] += 1
        k = min(st["formats"], key=lambda k: (n[k], st["formats"].index(k)))
        return k, f"format trial ({trial_done(st) + 1} of {st['trial_runs']})"
    b = best(st)
    return (b, "ranked best after the format trial") if b else ("", "")


def prompt_line(folder, st=None):
    """The FORMAT: line for the tailoring prompt (and the trial remembers the folder), or "" to let the skill choose."""
    st = st or settings()
    with _LOCK:
        k, why = pick(st)
        if not k:
            return ""
        if why.startswith("format trial"):
            t = trial_state()
            t["started"] = t.get("started") or datetime.now().isoformat(timespec="seconds")
            t["assigned"][Path(folder).name] = k
            TRIAL.parent.mkdir(exist_ok=True)
            TRIAL.write_text(json.dumps(t, indent=1))
    swap = " If the posting explicitly asks for a one-page resume, use Trevor instead and say so." if k == "jake" else ""
    return (f"\nFORMAT: {FORMATS[k]} ({why}). Use the {FORMATS[k]} format for this resume.{swap} "
            f"Write it in notes.md as `Format: {FORMATS[k]} ({why})` and \"{FORMATS[k]}\" in manifest.json.\n")


def announce_if_done(folder):
    """After a trial resume: when it was the last one, say which format won (activity feed + phone)."""
    st = settings()
    if st["choose"] != "auto" or Path(folder).name not in trial_state()["assigned"] or trial_done(st) != st["trial_runs"]:
        return False
    r = [x for x in ranking(st) if x["resumes"]]
    if not r:
        return False
    import notify
    import progress
    msg = ("Format trial done: " + ", ".join(f"{i}. {x['name']} (avg ATS {x['avg_ats']}%, {x['resumes']} resumes)"
                                             for i, x in enumerate(r, 1)) + f". From now on: {r[0]['name']}.")
    progress.event("tailor", msg, level="ok")
    notify.send("Resume formats", msg, path="/#formatsPanel")
    return True


if __name__ == "__main__":
    st = settings()
    print(f"choose = {st['choose']}; trial: {trial_done(st)} of {st['trial_runs']} done" + (" (running)" if in_trial(st) else ""))
    for i, r in enumerate(ranking(st), 1):
        print(f"{i}. {r['name']:7} resumes {r['resumes']:3} (trial {r['trial']}), avg ATS {r['avg_ats']}, sent {r['sent']}, "
              f"replies {r['replies']}, interviews {r['interviews']}  [ranked by {r['by']}]")
    k, why = pick(st)
    print(f"next resume: {FORMATS.get(k, 'the skill chooses')}" + (f" ({why})" if why else ""))
