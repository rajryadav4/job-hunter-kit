#!/usr/bin/env python3
"""
End-of-day handover note: what happened since the last one, what is still waiting on you, what worked.

    python handover.py           write reports/handover/Handover_YYYY-MM-DD.md (since the last handover, at most a week)
    python handover.py --print   ...and print it

Written by itself once a day (housekeeping, at the top list's daily refresh, when your applying day turns over), and
from the dashboard. A later Claude Code session can read it to pick up where things stand. It holds job titles,
companies, counts and file names only: no answers, codes or keys.
"""
import json
import re
import sys
import tomllib
from datetime import datetime, timedelta
from pathlib import Path

import ledger
import progress

ROOT = Path(__file__).resolve().parent
APPS = ROOT / "applications"
OUT = ROOT / "reports" / "handover"
LAST = ROOT / "data" / "last_handover.txt"


def _cfg():
    try:
        return tomllib.loads((ROOT / "config.toml").read_text())
    except Exception:
        return {}


def _since(now):
    try:
        t = datetime.fromisoformat(LAST.read_text().strip())
        return max(t, now - timedelta(days=7))
    except Exception:
        return now - timedelta(days=1)


def _when(p):
    return datetime.fromtimestamp(p.stat().st_mtime).astimezone()


def _md(x):
    return re.sub(r"\s+", " ", str(x or "")).replace("|", "\\|").strip()


def collect(since, now):
    """Everything the note says, as plain data (also used by the tests and the dashboard)."""
    import approval
    import status
    entries = ledger.load()
    sent = []
    for e in entries:
        try:
            if since <= datetime.fromisoformat(e["applied_at"]) <= now:
                sent.append(e)
        except Exception:
            pass
    tailored, blocked = [], []
    for mf in APPS.glob("*/manifest.json"):
        if not since <= _when(mf) <= now:
            continue
        try:
            m = json.loads(mf.read_text())
            j = json.loads((mf.parent / "job.json").read_text())
        except Exception:
            continue
        (blocked if m.get("eligibility") == "blocked" else tailored).append(
            {"title": j.get("title", ""), "company": j.get("company", ""), "reason": m.get("eligibility_reason", ""),
             "ats": m.get("ats_after"), "format": m.get("format", "")})
    rows = status.collect()
    needs = [r for r in rows if r["status"] in ("Needs you", "Waiting for your code")]
    problems, seen = [], set()
    feed, _ = progress.feed()
    for ev in feed:
        try:
            t = datetime.fromisoformat(ev["t"])
            t = t if t.tzinfo else t.astimezone()
        except Exception:
            continue
        if ev.get("level") == "error" and since <= t <= now:
            msg = re.sub(r"\d+", "#", ev.get("msg", ""))[:90]  # the same problem with other numbers counts once
            if msg not in seen:
                seen.add(msg)
                problems.append(ev.get("msg", "")[:200])
    sites = {}
    for e in sent:
        if e.get("by") == "auto":
            s = ledger.ats_of(e.get("url", "")) or (e.get("source") or "other")
            sites[s] = sites.get(s, 0) + 1
    cap = int(_cfg().get("auto_apply", {}).get("max_submits_per_day", 20))
    return {"since": since, "now": now, "sent": sent, "tailored": tailored, "blocked": blocked, "needs": needs,
            "waiting_ok": approval.waiting(), "follow_ups": ledger.follow_ups_due(entries), "problems": problems[:10],
            "sites": sites, "cap": cap, "responses": ledger.response_stats(entries)["totals"], "total": len(entries)}


def render(d):
    auto = sum(1 for e in d["sent"] if e.get("by") == "auto")
    r = d["responses"]
    lines = [f"# Handover: {d['now']:%A %b %d, %Y}", "",
             f"Covers {d['since']:%b %d %H:%M} to {d['now']:%b %d %H:%M}. Read this first to pick up where things stand.", "",
             "## In numbers", "",
             f"- Sent: **{len(d['sent'])}** ({auto} by itself, {len(d['sent']) - auto} by you); daily limit {d['cap']}",
             f"- Resumes tailored: {len(d['tailored'])}; not eligible after reading the posting: {len(d['blocked'])}",
             f"- Waiting on you: {len(d['needs'])} need you, {len(d['waiting_ok'])} wait for your OK, "
             f"{len(d['follow_ups'])} follow-up(s) due",
             f"- All time: {d['total']} applications; {r['interview'] + r['offer']} interview(s), {r['offer']} offer(s), "
             f"{r['rejected']} rejected, {r['waiting']} still waiting", ""]
    if d["needs"] or d["waiting_ok"] or d["follow_ups"]:
        lines += ["## Waiting on you", ""]
        lines += [f"- Needs you: {_md(n['title'])} @ {_md(n['company'])}" + (f" ({_md(n['reason'])[:120]})" if n.get("reason") else "")
                  for n in d["needs"]]
        lines += [f"- Waiting for your OK (#{w['n']}): {_md(w['title'])} @ {_md(w['company'])}" for w in d["waiting_ok"]]
        lines += [f"- Follow up (due {ledger.follow_up(e)}): {_md(e.get('title'))} @ {_md(e.get('company'))}" for e in d["follow_ups"]]
        lines.append("")
    if d["sent"]:
        lines += ["## Sent", "", "| Time | Role | Company | By | Fit | ATS | Resume |", "|---|---|---|---|---|---|---|"]
        for e in sorted(d["sent"], key=lambda e: e.get("applied_at", "")):
            lines.append(f"| {e.get('applied_at', '')[11:16]} | {_md(e.get('title'))} | {_md(e.get('company'))} | "
                         f"{'itself' if e.get('by') == 'auto' else 'you'} | {e.get('fit') if e.get('fit') is not None else '-'} | "
                         f"{e.get('ats_after') if e.get('ats_after') is not None else '-'} | {_md((e.get('resume') or '').split('/')[-1])} |")
        lines.append("")
    if d["sites"]:
        lines += ["## What worked", "", "Sent by itself on: " + ", ".join(f"{k} ({v})" for k, v in
                                                                         sorted(d["sites"].items(), key=lambda x: -x[1])), ""]
    if d["blocked"]:
        lines += ["## Not eligible", ""] + [f"- {_md(b['title'])} @ {_md(b['company'])}: {_md(b['reason'])[:140]}"
                                            for b in d["blocked"][:15]] + [""]
    if d["problems"]:
        lines += ["## Problems", ""] + [f"- {_md(p)}" for p in d["problems"]] + [""]
    return "\n".join(lines)


def write(now=None, notify_phone=True):
    """Write the note (and remember when). Returns its path."""
    now = now or datetime.now().astimezone()
    d = collect(_since(now), now)
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"Handover_{now:%Y-%m-%d}.md"
    path.write_text(render(d))
    LAST.parent.mkdir(exist_ok=True)
    LAST.write_text(now.isoformat(timespec="seconds"))
    if notify_phone:
        import notify
        notify.send("Handover", f"{len(d['sent'])} sent, {len(d['needs'])} need you, {len(d['waiting_ok'])} wait for your OK, "
                    f"{len(d['follow_ups'])} follow-up(s) due", path="/#trackerPanel")
    return path


def enabled():
    return bool(_cfg().get("tracker", {}).get("handover", True))


if __name__ == "__main__":
    p = write(notify_phone=False)
    print(f"wrote {p.relative_to(ROOT)}")
    if "--print" in sys.argv:
        print(p.read_text())
