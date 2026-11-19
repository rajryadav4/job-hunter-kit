#!/usr/bin/env python3
"""
Writes reports/applications_summary.md: every job the pipeline has handled,
grouped as Submitted / Waiting for you / Skipped / Not eligible / Tailoring failed.

Run any time:  python status.py      (apply.py also runs it at the end of each session)
"""
import json
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
APPS = ROOT / "applications"
OUT = ROOT / "reports" / "applications_summary.md"


def load(p):
    try:
        return json.loads(p.read_text())
    except Exception:
        return {}


def collect():
    rows = []
    for f in sorted(APPS.glob("*")):
        if not f.is_dir():
            continue
        j, m = load(f / "job.json"), load(f / "manifest.json")
        notes = f / "notes.md"
        head = notes.read_text().splitlines()[0] if notes.exists() else ""
        by = (f / "submitted_by.txt").read_text().strip() if (f / "submitted_by.txt").exists() else ""
        if (f / "submitted.flag").exists() and (f / "verify.flag").exists():
            status, when = "Submitted (check confirmation)", (f / "submitted.flag").read_text().strip()
        elif (f / "submitted.flag").exists():
            status, when = "Submitted", (f / "submitted.flag").read_text().strip()
        elif (f / "skipped.flag").exists():
            reason = (f / "skipped.flag").read_text().strip()
            status = "Not eligible" if reason == "ineligible" or m.get("eligibility") == "blocked" else \
                     "Skipped (low fit)" if reason.startswith(("low fit", "low ATS")) else "Skipped"
            when = "" if reason == "ineligible" else reason
        elif m.get("eligibility") == "blocked":
            status, when = "Not eligible", ""
        elif (f / "code.flag").exists():
            status, when = "Waiting for your code", ""
        elif (f / "needs_you.flag").exists():
            status, when = "Needs you", ""
        elif m:
            status, when = "Waiting for you", ""
        else:
            status, when = "Tailoring failed", ""
        fill = load(f / "fill_log.json")
        rows.append({
            "status": status, "when": when, "company": j.get("company") or m.get("company", "?"),
            "title": j.get("title") or m.get("title", "?"), "url": j.get("url", ""),
            "source": j.get("source", ""), "folder": f.name, "head": head,
            "reason": (f / "needs_you.flag").read_text().strip() if status in ("Needs you", "Waiting for your code")
                      and (f / "needs_you.flag").exists() else
                      (f / "verify.flag").read_text().strip() if status == "Submitted (check confirmation)" else
                      m.get("eligibility_reason", ""),
            "by": by,
            "filled": len(fill.get("filled", [])), "needs_you": len(fill.get("todo", [])) + len(set(fill.get("unmatched", []))),
            "resume": m.get("resume_pdf") or "",
        })
    return rows


def write():
    rows = collect()
    order = ["Submitted", "Submitted (check confirmation)", "Waiting for your code", "Needs you", "Waiting for you", "Skipped",
             "Skipped (low fit)", "Not eligible", "Tailoring failed"]
    counts = {s: sum(r["status"] == s for r in rows) for s in order}
    md = lambda x: (x or "").replace("|", "\\|")
    lines = [f"# Applications summary — {datetime.now():%b %d, %Y %I:%M %p}", "",
             " · ".join(f"**{counts[s]}** {s.lower()}" for s in order), ""]
    for s in order:
        group = [r for r in rows if r["status"] == s]
        if not group:
            continue
        lines += [f"## {s} ({len(group)})", ""]
        if s.startswith("Submitted"):
            lines += ["| Date | Role | Company | By | Fields filled | Resume sent |", "|---|---|---|---|---|---|"]
            for r in sorted(group, key=lambda r: r["when"], reverse=True):
                lines.append(f"| {r['when'][:16].replace('T', ' ')} | [{md(r['title'])}]({r['url']}) | {md(r['company'])} "
                             f"| {r['by'] or 'you'} | {r['filled']} | `{r['folder']}/{r['resume']}` |"
                             + (f" ⚠️ {md(r['reason'])}" if r['reason'] and s != "Submitted" else ""))
        else:
            for r in group:
                extra = f" — {r['reason']}" if s in ("Not eligible", "Needs you", "Waiting for your code") and r["reason"] else \
                        f" — {r['head']}" if r["head"] else ""
                lines.append(f"- [{md(r['title'])} @ {md(r['company'])}]({r['url']}){md(extra)}")
        lines.append("")
    # every answer sent, per submitted application
    sub = [r for r in rows if r["status"].startswith("Submitted")]
    if sub:
        lines += ["## Answers submitted", ""]
        for r in sorted(sub, key=lambda r: r["when"], reverse=True):
            fill = load(APPS / r["folder"] / "fill_log.json")
            lines += [f"### {md(r['title'])} @ {md(r['company'])} ({r['when'][:10]})", "",
                      f"Full details: `applications/{r['folder']}/answers_used.md`", ""]
            lines += [f"- {md(q)[:90]} → **{md(a)[:120]}**".replace("\n", " ") for q, a in fill.get("filled", [])]
            lines.append("")
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text("\n".join(lines))
    return OUT, counts


if __name__ == "__main__":
    path, counts = write()
    print(" · ".join(f"{v} {k.lower()}" for k, v in counts.items()))
    print(f"-> {path}")
