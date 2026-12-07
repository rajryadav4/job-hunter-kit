#!/usr/bin/env python3
"""
Permanent record of every application sent (data/applied.json), automatically or by you.

- has_applied(job) is checked before tailoring and before applying, by link, by the posting's own ID on its application
  system (the same Ashby job as .../<id> and .../<id>/application?embed=true) AND by company + title, so the same job
  is never applied to twice (even if it's reposted or listed on another site).
- The dashboard's tracker reads this file.
"""
import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LEDGER = ROOT / "data" / "applied.json"
APPS = ROOT / "applications"


def _norm(x):
    return re.sub(r"[^a-z0-9]+", " ", (x or "").lower()).strip()


def job_key(company, title):
    """Same rule as the search's duplicate check: ignores case, punctuation and '(Summer 2027)' suffixes."""
    title = re.sub(r"\([^)]*\)", "", (title or "").lower())
    return re.sub(r"[^a-z0-9]+", "", (company or "").lower()) + "|" + _norm(title)


SUFFIX_RE = re.compile(r"\b(inc|incorporated|llc|corp|corporation|co|company|ltd|limited|plc|gmbh|group|holdings|the)\b\.?")


def same_key(company, title):
    """job_key with the company's Inc./LLC/Corp... left out: "AiDASH, Inc." on Greenhouse and "AiDASH" on a job board
    are one employer (rule: never apply twice)."""
    plain = re.sub(r"[^a-z0-9]+", "", SUFFIX_RE.sub(" ", (company or "").lower()))
    return (plain + job_key("", title)) if plain else job_key(company, title)


# The posting's own ID on its application system, wherever the link to it comes from
POSTING_ID_RES = [
    ("greenhouse", re.compile(r"greenhouse\.io/(?:[\w-]+/)?jobs/(\d{5,})|[?&]gh_jid=(\d{5,})|"
                                       r"greenhouse\.io/embed/job_app\?[^#]*\btoken=(\d{5,})", re.I)),
    ("lever", re.compile(r"lever\.co/[\w.-]+/([0-9a-f]{8}-[0-9a-f-]{27})", re.I)),
    ("ashby", re.compile(r"ashbyhq\.com/[\w.%-]+/([0-9a-f]{8}-[0-9a-f-]{27})", re.I)),
    ("smartrecruiters", re.compile(r"smartrecruiters\.com/[\w-]+/(\d{9,})", re.I)),
    ("workable", re.compile(r"apply\.workable\.com/(?:[\w-]+/)?j/([0-9a-f]{6,})", re.I)),
]


def posting_id(url):
    """"ashby:<id>" for a link to one posting on a known application system, else ''."""
    for ats, rx in POSTING_ID_RES:
        m = rx.search(url or "")
        if m:
            return f"{ats}:{next(g for g in m.groups() if g).lower()}"
    return ""


def load():
    try:
        return json.loads(LEDGER.read_text())
    except Exception:
        return []


def _save(entries):
    LEDGER.parent.mkdir(exist_ok=True)
    tmp = LEDGER.with_suffix(".tmp")
    tmp.write_text(json.dumps(entries, indent=1))
    tmp.replace(LEDGER)
    try:  # the Excel tracker follows every change ([tracker] excel; skipped quietly without openpyxl)
        import tracker
        tracker.update()
    except Exception:
        pass


# One job under two employer names: "LinkedIn Job Wrapping" on greenhouse.io/artefactlinkedin and "Artefact North
# America" on a job board are the same Artefact posting. Same title + a shared distinctive name word (or that word in the
# other's application-system board name) = the same job (rule: never apply twice).
GENERIC = set("""north south east west america americas american usa global international worldwide technologies
technology tech systems system solutions services service software digital data group partners consulting company
corporation entertainment power energy health healthcare financial finance capital bank insurance media labs
network networks industries engineering research foundation university college institute online interactive
platform platforms security robotics intelligence analytics cloud mobile games studios studio brands products""".split())
BOARD_RES = [re.compile(r) for r in (
    r"greenhouse\.io/(?:embed/job_app\?for=)?([\w-]+)", r"[?&]for=([\w-]+)", r"jobs\.ashbyhq\.com/([\w.%-]+)",
    r"jobs\.(?:eu\.)?lever\.co/([\w-]+)", r"apply\.workable\.com/([\w-]+)", r"jobs\.smartrecruiters\.com/([\w-]+)",
    r"ats\.rippling\.com/([\w-]+)", r"//([\w-]+)\.(?:breezy\.hr|recruitee\.com|bamboohr\.com)")]


def title_key(title):
    return job_key("", title)


def name_words(company):
    """The distinctive words of an employer's name ("Artefact North America" -> {"artefact"})."""
    return {w for w in _norm(SUFFIX_RE.sub(" ", (company or "").lower())).split() if len(w) >= 4 and w not in GENERIC}


def board_name(url):
    """The employer's name on its application system's link ("artefactlinkedin"), or ''."""
    for rx in BOARD_RES:
        m = rx.search(url or "")
        if m and m.group(1).lower() not in ("embed", "jobs", "oneclick-ui"):
            return re.sub(r"[^a-z0-9]", "", m.group(1).lower())
    return ""


def same_employer(c1, u1, c2, u2):
    w1, w2, b1, b2 = name_words(c1), name_words(c2), board_name(u1), board_name(u2)
    if w1 & w2 or (b1 and b1 == b2):
        return True
    return any(len(w) >= 5 and w in b for ws, b in ((w2, b1), (w1, b2)) if b for w in ws)


def has_applied(company="", title="", url="", entries=None):
    """The earlier application for this job, or None."""
    k, sk, u, pid = job_key(company, title), same_key(company, title), (url or "").strip().lower(), posting_id(url)
    tk = title_key(title)
    for e in entries if entries is not None else load():
        if (u and e.get("url", "").strip().lower() == u) or e.get("key") == k or (pid and posting_id(e.get("url")) == pid) \
                or same_key(e.get("company"), e.get("title")) == sk \
                or (title and title_key(e.get("title")) == tk and same_employer(company, url, e.get("company"), e.get("url"))):
            return e
    return None


ATS_RE = re.compile(r"(greenhouse|ashbyhq|lever\.co|workable|breezy\.hr|recruitee|rippling|bamboohr|smartrecruiters|"
                    r"applytojob|jobvite|teamtailor|pinpointhq|myworkdayjobs|icims|taleo)", re.I)


def ats_of(url):
    """The application site a link is on ("greenhouse", "ashbyhq", "lever"...), or "" (a company page, a short link)."""
    m = ATS_RE.search(re.sub(r"^\w+://", "", url or "").split("/")[0])
    return m.group(1).lower().split(".")[0] if m else ""


def proven_sites(entries=None):
    """{site: n}: application sites where Job Hunter has sent applications all by itself (by "auto"), read from each
    application's own form link (a GitHub-list short link goes by where it led)."""
    out = {}
    for e in entries if entries is not None else load():
        if e.get("by") != "auto":
            continue
        link = e.get("url", "")
        try:
            j = json.loads((ROOT / "applications" / (e.get("folder") or "-") / "job.json").read_text())
            link = j.get("apply_url") or link
        except Exception:
            pass
        site = ats_of(link) or ats_of(e.get("url", ""))
        if site:
            out[site] = out.get(site, 0) + 1
    return out


def on_proven_site(j, sites):
    """This job's form is on a site where an application went through by itself before."""
    return bool(sites) and (ats_of(j.get("apply_url") or "") or ats_of(j.get("url", ""))) in sites


def index(entries=None):
    """(links and posting IDs, keys) sets for fast checks over many jobs."""
    entries = entries if entries is not None else load()
    urls = {e.get("url", "").strip().lower() for e in entries if e.get("url")}
    by_title = {}  # title -> [(company, url)], for the same job under another employer name
    for e in entries:
        if e.get("title"):
            by_title.setdefault(title_key(e["title"]), []).append((e.get("company"), e.get("url")))
    return urls | {posting_id(u) for u in urls} - {""}, {e.get("key") for e in entries} | {
        "same:" + same_key(e.get("company"), e.get("title")) for e in entries if e.get("title")}, by_title


def in_index(idx, company, title, url):
    urls, keys = idx[0], idx[1]
    pid = posting_id(url)
    if (url or "").strip().lower() in urls or bool(pid and pid in urls) or job_key(company, title) in keys \
            or "same:" + same_key(company, title) in keys:
        return True
    by_title = idx[2] if len(idx) > 2 else {}
    return any(same_employer(company, url, c, u) for c, u in by_title.get(title_key(title), []))


def age_days(posted, at=None):
    if not posted:
        return None
    try:
        p = datetime.fromisoformat(posted)
        if p.tzinfo is None:
            p = p.replace(tzinfo=timezone.utc)
        at = at or datetime.now(timezone.utc)
        return round((at - p).total_seconds() / 86400, 1)
    except Exception:
        return None


def _shot(folder, base):
    for ext in (".png", ".jpg"):  # .jpg once housekeeping has made an old one smaller
        if (Path(folder) / f"{base}{ext}").exists():
            return f"{base}{ext}"
    return ""


def record(folder, job, manifest=None, by="auto", confirmed=True, note="", applied_at=None):
    """Add one application (no-op if it's already there)."""
    entries = load()
    if has_applied(job.get("company"), job.get("title"), job.get("url"), entries):
        return
    manifest = manifest or {}
    folder = Path(folder)
    notes = folder / "notes.md"
    head = notes.read_text().splitlines()[0] if notes.exists() else ""
    fit = re.search(r"Fit:\s*(\d+)/10", head)
    ats = re.search(r"ATS:\s*([\d.]+)%?\s*->\s*([\d.]+)%", head)
    fmt = re.search(r"Format:\s*([^(|]+)", head)
    when = applied_at or datetime.now().astimezone()
    if isinstance(when, str):
        when = datetime.fromisoformat(when)
    if when.tzinfo is None:
        when = when.astimezone()
    cover = manifest.get("cover_letter_pdf") or next((p.name for p in folder.glob("*_Cover_Letter.pdf")), None)
    rel = lambda name: f"applications/{folder.name}/{name}" if name and (folder / name).exists() else None
    entries.append({
        "key": job_key(job.get("company"), job.get("title")),
        "company": job.get("company", ""), "title": job.get("title", ""), "url": job.get("url", ""),
        "location": job.get("location", ""), "source": job.get("source", ""), "kind": job.get("kind", ""),
        "posted": job.get("posted"), "posted_estimated": bool(job.get("posted_estimated")),
        "applied_at": when.isoformat(timespec="seconds"),
        "age_days": age_days(job.get("posted"), when.astimezone(timezone.utc)),
        "resume": rel(manifest.get("resume_pdf")), "cover_letter": rel(cover),
        "answers": rel("answers_used.md"), "confirmation": rel(_shot(folder, "after_submit")),
        "format": fmt.group(1).strip() if fmt else manifest.get("format", ""),
        "fit": int(fit.group(1)) if fit else manifest.get("fit"),
        "score": job.get("score"),  # Claude's match score out of 100, when it was rated
        "ats_before": float(ats.group(1)) if ats else manifest.get("ats_before"),
        "ats_after": float(ats.group(2)) if ats else manifest.get("ats_after"),
        "by": by, "confirmed": confirmed, "note": note, "folder": folder.name,
        "follow_up": (when + timedelta(days=follow_up_days())).date().isoformat(), "next_step": NEXT_STEP,
    })
    _save(entries)


# ---------------------------------------------------------------- follow-ups

NEXT_STEP = "Follow up: message a recruiter or an alum there"


def follow_up_days():
    """[tracker] follow_up_days in config.toml (default 7; 0 = no follow-up dates)."""
    try:
        import tomllib
        return int(tomllib.loads((ROOT / "config.toml").read_text()).get("tracker", {}).get("follow_up_days", 7))
    except Exception:
        return 7


def follow_up(e, days=None):
    """The entry's follow-up date (YYYY-MM-DD), or "" when there's none: a reply came, you followed up already, or
    follow-ups are off. Entries from before follow-ups existed get applied date + follow_up_days."""
    if e.get("response") or e.get("followed_up_at"):
        return ""
    if e.get("follow_up"):
        return e["follow_up"]
    days = follow_up_days() if days is None else days
    try:
        return (datetime.fromisoformat(e["applied_at"]) + timedelta(days=days)).date().isoformat() if days else ""
    except Exception:
        return ""


def follow_ups_due(entries=None, today=None, days=None):
    """Applications whose follow-up date has come (no reply yet, not followed up), oldest first."""
    today = (today or date.today()).isoformat()
    entries = entries if entries is not None else load()
    due = [e for e in entries if (f := follow_up(e, days)) and f <= today]
    return sorted(due, key=lambda e: follow_up(e, days))


def set_follow_up(key, action, days=7):
    """action "done" (you followed up: no more reminders), "snooze" (remind again in `days` days) or "reset".
    Returns the entry, or None."""
    if action not in ("done", "snooze", "reset"):
        raise ValueError("unknown follow-up action")
    entries = load()
    for e in entries:
        if e.get("key") == key:
            if action == "done":
                e["followed_up_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
                e["next_step"] = "Followed up: wait for a reply"
            elif action == "snooze":
                e["follow_up"] = (date.today() + timedelta(days=days)).isoformat()
            else:
                e.pop("followed_up_at", None)
                e["next_step"] = NEXT_STEP
            _save(entries)
            return e
    return None


RESPONSES = {"interview": "Interview", "offer": "Offer", "rejected": "Rejected", "no_reply": "No reply"}


def set_response(key, response):
    """What came back for an application ("interview", "offer", "rejected", "no_reply", or "" to clear), from your
    taps on the dashboard. key: the entry's company|title key. Returns the entry, or None if there's no such one."""
    if response not in RESPONSES and response != "":
        raise ValueError("unknown response")
    entries = load()
    for e in entries:
        if e.get("key") == key:
            if response:
                e["response"], e["response_at"] = response, datetime.now().astimezone().isoformat(timespec="seconds")
            else:
                e.pop("response", None); e.pop("response_at", None)
            _save(entries)
            return e
    return None


def fit_band(fit):
    if not isinstance(fit, (int, float)):
        return "not rated"
    return "8-10" if fit >= 8 else "6-7" if fit >= 6 else "0-5"


def response_stats(entries=None):
    """Which applications get replies: counts of each response, and for each job site, fit band and resume format how
    many were sent, answered (interview, offer or rejection) and led to an interview."""
    entries = entries if entries is not None else load()
    totals = {k: sum(1 for e in entries if e.get("response") == k) for k in RESPONSES}
    totals["waiting"] = sum(1 for e in entries if not e.get("response"))

    def by(name, key):
        groups = {}
        for e in entries:
            g = groups.setdefault(key(e) or "unknown", {"name": key(e) or "unknown", "sent": 0, "replies": 0, "interviews": 0})
            g["sent"] += 1
            g["replies"] += e.get("response") in ("interview", "offer", "rejected")
            g["interviews"] += e.get("response") in ("interview", "offer")
        return sorted(groups.values(), key=lambda g: (-g["interviews"], -g["replies"], -g["sent"]))
    return {"totals": totals,
            "by": {"Job site": by("source", lambda e: re.sub(r"^GitHub .*", "GitHub lists", e.get("source") or "")),
                   "Fit": by("fit", lambda e: fit_band(e.get("fit"))),
                   "Resume format": by("format", lambda e: (e.get("format") or "").strip())}}


def backfill():
    """Add applications submitted before the ledger existed (from applications/*/submitted.flag)."""
    entries, added = load(), 0
    for f in sorted(APPS.glob("*/submitted.flag")):
        folder = f.parent
        try:
            job = json.loads((folder / "job.json").read_text())
        except Exception:
            continue
        if has_applied(job.get("company"), job.get("title"), job.get("url"), entries):
            continue
        try:
            manifest = json.loads((folder / "manifest.json").read_text())
        except Exception:
            manifest = {}
        by = (folder / "submitted_by.txt").read_text().strip() if (folder / "submitted_by.txt").exists() else "you"
        try:
            when = datetime.fromisoformat(f.read_text().strip()[:19])
        except Exception:
            when = datetime.fromtimestamp(f.stat().st_mtime)
        record(folder, job, manifest, by=by or "you", confirmed=not (folder / "verify.flag").exists(),
               note=(folder / "verify.flag").read_text().strip() if (folder / "verify.flag").exists() else "",
               applied_at=when)
        entries, added = load(), added + 1
    return added


# ---------------------------------------------------------------- CSV in and out (Tsenta's tracker format)

CSV_COLUMNS = ["Company Name", "Job Title", "Status", "Applied Date", "Job URL", "Notes", "Job Description"]
CSV_STATUS = {"": "Applied", "interview": "Interviewing", "offer": "Offer", "rejected": "Rejected", "no_reply": "Ghosted"}
CSV_RESPONSE = {v.lower(): k for k, v in CSV_STATUS.items()} | {"interview": "interview", "ghosted": "no_reply"}


def _jd(e):
    """The posting text saved with an application (jd.txt or job.json), else ''."""
    f = ROOT / "applications" / (e.get("folder") or "")
    if e.get("folder") and (f / "jd.txt").is_file():
        return (f / "jd.txt").read_text(errors="replace").strip()
    try:
        return (json.loads((f / "job.json").read_text()).get("description") or "").strip()
    except Exception:
        return ""


def export_csv(path, entries=None, skip_by=("tsenta",)):
    """Write the applications as a CSV in Tsenta's tracker format (its Import CSV takes it). Applications that came
    from another tool (by in skip_by) are left out so they don't go back to it twice. Returns how many rows."""
    import csv
    rows = [e for e in (entries if entries is not None else load()) if e.get("by") not in skip_by]
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=CSV_COLUMNS)
        w.writeheader()
        for e in rows:
            how = {"auto": "sent by Job Hunter", "you": "finished by you", "manual": "sent by you"}.get(e.get("by"), "")
            w.writerow({"Company Name": e.get("company", ""), "Job Title": e.get("title", ""),
                        "Status": CSV_STATUS.get(e.get("response") or "", "Applied"),
                        "Applied Date": (e.get("applied_at") or "")[:10], "Job URL": e.get("url", ""),
                        "Notes": "; ".join(x for x in ("Applied with Job Hunter" + (f" ({how})" if how else ""),
                                                       e.get("note") or "") if x),
                        "Job Description": _jd(e)})
    return len(rows)


def import_csv(path, by="tsenta", note="applied with Tsenta"):
    """Add applications from a tracker CSV (Tsenta's export: Company Name, Job Title, Status, Applied Date, Job URL...)
    to the ledger, so the never-twice rule covers jobs another tool already applied to. Rows already in the ledger
    are skipped; a Rejected / Interviewing / Offer / Ghosted status is kept. Returns (added, skipped)."""
    import csv
    added = skipped = 0
    with open(path, newline="", encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            company, title = (r.get("Company Name") or "").strip(), (r.get("Job Title") or "").strip()
            url = (r.get("Job URL") or "").strip()
            if not (company and title) or has_applied(company, title, url):
                skipped += 1
                continue
            try:
                when = datetime.fromisoformat((r.get("Applied Date") or "").strip()[:10] + "T12:00:00")
            except ValueError:
                when = datetime.now()
            slug = re.sub(r"[^a-z0-9]+", "-", f"{company} {title}".lower()).strip("-")[:60]
            record(ROOT / "applications" / f"{by}_{slug}", {"company": company, "title": title, "url": url,
                   "source": by.title()}, by=by, note=((r.get("Notes") or "").strip() or note), applied_at=when)
            response = CSV_RESPONSE.get((r.get("Status") or "").strip().lower(), "")
            if response:
                set_response(job_key(company, title), response)
            added += 1
    return added, skipped


if __name__ == "__main__":
    import sys
    if "--export-csv" in sys.argv:
        out = sys.argv[sys.argv.index("--export-csv") + 1]
        print(f"wrote {export_csv(out)} application(s) to {out}")
    elif "--import-csv" in sys.argv:
        a, s = import_csv(sys.argv[sys.argv.index("--import-csv") + 1])
        print(f"added {a} application(s) from the CSV, skipped {s} already there; ledger has {len(load())}")
    else:
        print(f"backfilled {backfill()} application(s); ledger has {len(load())}")
