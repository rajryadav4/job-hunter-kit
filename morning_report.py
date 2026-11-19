#!/usr/bin/env python3
"""
Morning report: what Job Hunter did since the last report (normally: overnight).

Writes reports/morning/report_YYYY-MM-DD.html (+ .md) and, with --open, opens it in your browser.
The 7:30 AM schedule runs:  python morning_report.py --open
"""
import html
import json
import os
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

import status

ROOT = Path(__file__).resolve().parent
APPS = ROOT / "applications"
OUT = ROOT / "reports" / "morning"
LAST = ROOT / "data" / "last_morning_report.txt"
LOG = ROOT / "logs" / "night.log"


def load(p):
    try:
        return json.loads(p.read_text())
    except Exception:
        return {}


def flag_time(p):
    try:
        return datetime.fromisoformat(p.read_text().strip()[:19])
    except Exception:
        return datetime.fromtimestamp(p.stat().st_mtime)


def collect(since):
    sub, needs, skipped, blocked, failed = [], [], [], [], []
    for f in sorted(APPS.glob("*")):
        if not f.is_dir():
            continue
        j, m = load(f / "job.json"), load(f / "manifest.json")
        notes = f / "notes.md"
        head = notes.read_text().splitlines()[0] if notes.exists() else ""
        row = {"title": j.get("title") or m.get("title", "?"), "company": j.get("company") or m.get("company", "?"),
               "url": j.get("url", ""), "folder": f.name, "head": head, "resume": m.get("resume_pdf") or ""}
        sf = f / "submitted.flag"
        if sf.exists() and flag_time(sf) >= since:
            row["when"] = flag_time(sf)
            row["by"] = (f / "submitted_by.txt").read_text().strip() if (f / "submitted_by.txt").exists() else "you"
            row["check"] = (f / "verify.flag").read_text().strip() if (f / "verify.flag").exists() else ""
            import housekeeping
            row["shot"] = housekeeping.shot(f, "after_submit")
            sub.append(row)
            continue
        if sf.exists():
            continue
        nf, kf = f / "needs_you.flag", f / "skipped.flag"
        if nf.exists() and flag_time(nf) >= since:
            needs.append({**row, "why": nf.read_text().strip()})
        elif kf.exists() and flag_time(kf) >= since:
            why = kf.read_text().strip()
            (blocked if why == "ineligible" else skipped).append(
                {**row, "why": m.get("eligibility_reason", "") if why == "ineligible" else why})
        elif not m and (f / "attempts.txt").exists() and datetime.fromtimestamp((f / "attempts.txt").stat().st_mtime) >= since:
            failed.append({**row, "why": "tailoring didn't finish (see claude_log.txt)"})
    return sub, needs, skipped, blocked, failed


def log_problems(since):
    """Account limits, crashes and similar from last night's log."""
    if not LOG.exists():
        return ["No run log found (logs/night.log): the night run may not have happened. Was the Mac on and plugged in?"]
    text = LOG.read_text(errors="replace")
    runs = text.split("=== run started")
    recent = [r for r in runs[1:] if _run_time(r) and _run_time(r) >= since]
    if not recent:
        return ["No run since the last report: the Mac may have been asleep, off, or logged out."]
    probs = []
    for r in recent:
        for pat, msg in [(r"Stopped: Claude account problem.*?Claude said: ([^\n]+)", "Claude account problem: {}"),
                         (r"Traceback \(most recent call last\)", "A script crashed; see logs/night.log"),
                         (r"`claude` CLI not found", "Claude Code wasn't found by the scheduled run"),
                         (r"pdflatex not found", "LaTeX (pdflatex) wasn't found by the scheduled run"),
                         (r"(\d+) source errors", "{} job sources had errors (details in the latest jobs report)")]:
            m = re.search(pat, r, re.S)
            if m:
                probs.append(msg.format(*(g.strip()[:160] for g in m.groups())))
    return sorted(set(probs))


def _run_time(chunk):
    m = re.search(r"^\s*(\d{4}-\d\d-\d\dT\d\d:\d\d)", chunk)
    return datetime.fromisoformat(m.group(1)) if m else None


def found_counts(since):
    n, scanned = 0, 0
    for r in sorted((ROOT / "reports").glob("jobs_*.md")):
        if datetime.fromtimestamp(r.stat().st_mtime) < since:
            continue
        t = r.read_text()
        m = re.search(r"\*\*(\d+) new matching jobs\*\* out of (\d+) scanned", t)
        if m:
            n += int(m.group(1)); scanned += int(m.group(2))
    return n, scanned


def main():
    since = flag_time(LAST) if LAST.exists() else datetime.now() - timedelta(hours=24)
    now = datetime.now()
    sub, needs, skipped, blocked, failed = collect(since)
    for r in sub:
        r["fit"] = re.sub(r"\s*\|\s*Format.*", "", r["head"]).replace("Fit: ", "").replace(" | ", " · ")
    probs = log_problems(since)
    new_jobs, scanned = found_counts(since)
    e = html.escape
    title = f"Job Hunter: {len(sub)} application{'s' if len(sub) != 1 else ''} sent"

    # ---------------- markdown
    md = [f"# Good morning — {now:%A, %b %d}", "",
          f"Since {since:%b %d %I:%M %p}: **{len(sub)} applied**, {len(needs)} need you (optional), "
          f"{len(blocked)} not eligible, {len(skipped)} skipped. Scanned {scanned} postings, {new_jobs} new matches.", ""]
    if sub:
        md += ["## Applied", "", "| Time | Role | Company | Fit / ATS | Resume |", "|---|---|---|---|---|"]
        for r in sorted(sub, key=lambda r: r["when"]):
            md.append(f"| {r['when']:%I:%M %p} | [{r['title']}]({r['url']}) | {r['company']} | {r['fit']} | "
                      f"`applications/{r['folder']}/{r['resume']}` |" + (f" ⚠️ {r['check']}" if r["check"] else ""))
    for name, rows in [("Need you (optional)", needs), ("Not eligible", blocked), ("Skipped", skipped), ("Tailoring failed", failed)]:
        if rows:
            md += ["", f"## {name}", ""] + [f"- [{r['title']} @ {r['company']}]({r['url']}) — {r['why']}" for r in rows]
    if probs:
        md += ["", "## Problems", ""] + [f"- {p}" for p in probs]
    md += ["", f"Every answer sent: `reports/applications_summary.md` · full history: `reports/applications_log.csv`"]

    # ---------------- html
    def rows_html(rows, why=True):
        return "".join(f"<li><a href='{e(r['url'])}'>{e(r['title'])}</a> · {e(r['company'])}"
                       + (f"<div class='why'>{e(r['why'])}</div>" if why else "") + "</li>" for r in rows)
    applied = "".join(
        f"<tr><td>{r['when']:%I:%M %p}</td><td><a href='{e(r['url'])}'>{e(r['title'])}</a></td><td>{e(r['company'])}</td>"
        f"<td>{e(r['fit'])}</td>"
        f"<td><a href='../../applications/{e(r['folder'])}/{e(r['resume'])}'>resume</a>"
        + (f" · <a href='../../applications/{e(r['folder'])}/answers_used.md'>answers</a>")
        + (f" · <a href='../../applications/{e(r['folder'])}/{r['shot']}'>confirmation</a>" if r["shot"] else "")
        + (f"<div class='why'>⚠️ {e(r['check'])}</div>" if r["check"] else "") + "</td></tr>"
        for r in sorted(sub, key=lambda r: r["when"]))
    sections = ""
    for name, rows in [("Need you (optional)", needs), ("Not eligible", blocked), ("Skipped", skipped), ("Tailoring failed", failed)]:
        if rows:
            sections += f"<section class='card'><h2>{name} ({len(rows)})</h2><ul>{rows_html(rows)}</ul></section>"
    if probs:
        sections += "<section class='card'><h2>Problems</h2><ul class='prob'>" + "".join(f"<li>{e(p)}</li>" for p in probs) + "</ul></section>"
    import glass
    css = """main{max-width:900px;margin:0 auto;padding:36px 20px 60px}h1{font-size:30px;font-weight:700;margin:0 0 4px}
h2{font-size:19px;font-weight:600;margin:0 0 10px}.sum{color:var(--mut);font-size:15px}
.big{font-size:46px;font-weight:700;letter-spacing:-.02em;margin:14px 0 2px;background:linear-gradient(120deg,var(--accent),var(--accent-2));
  -webkit-background-clip:text;background-clip:text;color:transparent}
table{width:100%;border-collapse:collapse;font-size:15px}td{padding:10px 8px;border-top:1px solid var(--line);vertical-align:top}
tr:first-child td{border-top:0}td:first-child{white-space:nowrap}.why{color:var(--mut);font-size:14px}.prob li{color:var(--warn)}
.wrap{overflow-x:auto}ul{margin:0;padding-left:20px}li{margin:6px 0}"""
    applied_html = (f"<section class='card'><h2>Applied</h2><div class='wrap'><table>{applied}</table></div></section>" if sub
                    else "<section class='card'><p style='margin:0'>No applications were sent since the last report.</p></section>")
    body = (f"<main><div class='top'><h1>Good morning</h1>{glass.TOGGLE}</div>"
            f"<div class='sum'>{now:%A, %B %d} · since {since:%b %d, %I:%M %p}</div>"
            f"<div class='big'>{len(sub)} applied</div>"
            f"<div class='sum' style='margin-bottom:22px'>{len(needs)} need you (optional) · {len(blocked)} not eligible · {len(skipped)} skipped · "
            f"{scanned} postings scanned, {new_jobs} new matches</div>{applied_html}{sections}"
            "<p class='sum' style='margin-top:30px'>Every answer sent is in reports/applications_summary.md · full history in "
            "reports/applications_log.csv</p></main>")
    page = glass.page(e(title), body, css)

    OUT.mkdir(parents=True, exist_ok=True)
    out_html = OUT / f"report_{now:%Y-%m-%d}.html"
    out_html.write_text(page)
    (OUT / f"report_{now:%Y-%m-%d}.md").write_text("\n".join(md) + "\n")
    if "--keep-window" not in sys.argv:  # the end-of-run report doesn't move the "since" time for the morning report
        LAST.parent.mkdir(exist_ok=True)
        LAST.write_text(now.isoformat(timespec="seconds"))
    status.write()
    print(f"{len(sub)} applied, {len(needs)} need you, {len(blocked)} not eligible, {len(skipped)} skipped -> {out_html}")
    try:
        import progress
        if progress.is_active():
            progress.stage("report", "done", f"{len(sub)} applied since the last report")
            progress.event("report", f"Report ready: {len(sub)} applied since the last report", level="ok", link=f"/files/reports/morning/{out_html.name}")
    except Exception:
        pass
    if "--open" in sys.argv:
        import subprocess
        import notify
        import platforms
        platforms.open_path(out_html)
        codes = [r for r in needs if (APPS / r["folder"] / "code.flag").exists()]
        notify.mac("Job Hunter", f"{len(sub)} applications sent overnight")
        if notify.cfg().get("morning_report", True) and notify.cfg().get("phone", True) and notify.env("JH_NTFY_TOPIC") \
                and os.environ.get("JH_NO_NOTIFY") != "1":
            report = f"/files/reports/morning/{out_html.name}"
            ok, msg = notify.phone(phone_text(sub, needs, codes, report), "Good morning", path=report, tags="sunrise")
            print("Sent the report to your phone" if ok else f"Couldn't send the report to your phone: {msg}")


def phone_text(sub, needs, codes, report_path):
    """The morning report as one text message: every application sent, with the resume used."""
    import notify
    lines = [f"Job Hunter applied to {len(sub)} job{'s' if len(sub) != 1 else ''} since the last report."]
    for n, r in enumerate(sorted(sub, key=lambda r: r["when"]), 1):
        lines.append(f"{n}. {r['title']}, {r['company']}" + (f"\n   Resume: {r['resume']}" if r["resume"] else "")
                     + (" (check the confirmation)" if r.get("check") else ""))
    if codes:
        lines.append(f"\n{len(codes)} waiting for the code from your email: tap Finish on the dashboard.")
    if len(needs) - len(codes):
        lines.append(f"{len(needs) - len(codes)} need you (optional).")
    lines.append(f"\nTap to open the full report with resumes and answers: {notify.link(report_path)}")
    return "\n".join(lines)


if __name__ == "__main__":
    main()
    import housekeeping
    housekeeping.daily()  # backups and old screenshots, once a day (if the top list's refresh hasn't already)
