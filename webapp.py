#!/usr/bin/env python3
"""
Data for the dashboard's main screens (app.html): the job feed, resumes and the review diff, the tracker
pipeline (add, import, export), the pasted-email inbox, networking pages and the Auto Apply summary.

Every function here works from local files (data/pool.json, data/applied.json, applications/, config.toml). Nothing
reads your email or calls a new outside service: the inbox only files messages you paste in yourself, and
networking links point at public search pages. Only `outreach()` uses Claude, and only when you ask for a draft.
"""
import difflib
import json
import re
import tempfile
import urllib.parse
from datetime import datetime
from pathlib import Path

import ledger
import shortlist

ROOT = Path(__file__).resolve().parent
APPS = ROOT / "applications"
INBOX = ROOT / "data" / "inbox.json"
QUEUE = ROOT / "data" / "apply_queue.json"  # jobs you tapped Apply on, applied one batch at a time in the background
RESUME_PROFILES = [  # your own resumes (not tailored for one job), newest first
    ("general_best_resume", "General (1 page)"),
    ("general_best_resume", "General (2 pages)"),
    ("general_mscs_resume", "MSCS co-op template"),
]
WORKPLACE_RE = {"Remote": re.compile(r"\bremote\b", re.I), "Hybrid": re.compile(r"\bhybrid\b", re.I)}
PAY_RE = re.compile(r"\$\s?\d[\d,.]*\s?(?:k|K)?(?:\s?[-–]\s?\$?\s?\d[\d,.]*\s?(?:k|K)?)?(?:\s?(?:/|per)\s?(?:hr|hour|yr|year))?")


# ------------------------------------------------------------------------------------------------ job feed

def _workplace(e):
    text = f"{e.get('location', '')} {e.get('title', '')}"
    for k, rx in WORKPLACE_RE.items():
        if rx.search(text):
            return k
    return "On-site"


def _pay(e):
    import fetch_jobs  # the same pattern as the job details ("$18.00 USD/hr", "$40 - $45 /hr")
    m = fetch_jobs.PAY_AMOUNT_RE.search(e.get("description") or "")
    return m.group(0).strip() if m else ""


# Browse jobs: every job carries tags you filter by yourself (nothing is hidden for you)
JOB_TYPES = ["Internship & co-op", "New grad & entry level", "Other"]
INTERN_RE = re.compile(r"\b(intern|interns|internship|co-?op|coop|co-operative|apprentice(ship)?|fellowship)\b", re.I)
NEWGRAD_RE = re.compile(r"\b(new[- ]?grads?|new graduates?|graduate|entry[- ]level|junior|jr\.?|early[- ]career|university|campus|"
                        r"associate|residency|(engineer|developer|analyst|scientist)\s*(i|1))\b", re.I)
FIELD_TAGS = [
    ("Software & CS", re.compile(r"software|developer|\bswe\b|\bsde\b|full[- ]?stack|back[- ]?end|front[- ]?end|\bweb\b|mobile|\bios\b|android|"
                                 r"programm|computer science|devops|\bcloud\b|site reliability|\bsre\b|security|cyber|infrastructure|"
                                 r"platform eng|\bqa\b|test automation|\bit\b|information technology|systems? engineer|\bapplication", re.I)),
    ("Data & AI/ML", re.compile(r"\bdata\b|machine learning|\bml\b|\bai\b|artificial intelligence|analytic|\banalyst\b|scien(ce|tist)|"
                                r"deep learning|\bnlp\b|computer vision|\bllm|quant", re.I)),
    ("Product & design", re.compile(r"product (manag|design|analy)|\bpm\b|\bux\b|\bui\b|designer|user research", re.I)),
    ("Electrical & hardware", re.compile(r"electrical|hardware|firmware|embedded|\basic\b|\bfpga\b|\brf\b|circuit|semiconductor|silicon|"
                                         r"electronics|power systems|signal processing|\bdsp\b", re.I)),
    ("Mechanical & manufacturing", re.compile(r"mechanical|manufactur|aerospace|automotive|industrial|process engineer|production|"
                                              r"mechatronic|propulsion|thermal|supply chain", re.I)),
    ("Civil & construction", re.compile(r"\bcivil\b|structural|construction|environmental|geotech|transportation eng", re.I)),
    ("Chemical & materials", re.compile(r"chemical|chemistry|materials|polymer", re.I)),
    ("Biomedical & health", re.compile(r"biomedical|\bbio|clinical|health|pharma|medical|life science", re.I)),
    ("Business & finance", re.compile(r"business|financ|accounting|marketing|\bsales\b|operations|consult|human resources|\bhr\b|"
                                      r"strategy|investment|banking|legal|recruit", re.I)),
]


SEASON_RE = re.compile(r"\b(spring|summer|fall|autumn|winter)\s*'?(20\d\d|\d\d)\b", re.I)


def season(e):
    """The internship's term(s), e.g. ["Summer 2027"]: from a GitHub list's terms, else the title; [] when not said."""
    got = [str(t) for t in e.get("terms") or []]
    if not got:
        got = [f"{m.group(1).title().replace('Autumn', 'Fall')} {m.group(2) if len(m.group(2)) == 4 else '20' + m.group(2)}"
               for m in SEASON_RE.finditer(e.get("title", ""))]
    return list(dict.fromkeys(got))


def job_type(e):
    t = e.get("title", "")
    if INTERN_RE.search(t):
        return "Internship & co-op"
    if NEWGRAD_RE.search(t) or str(e.get("source", "")).startswith("GitHub"):  # the GitHub lists are internships or new grad
        return "New grad & entry level"
    return "Other"


def job_fields(e):
    """The fields a job belongs to, from its title (else the start of its posting): one or more of FIELD_TAGS."""
    for text in (e.get("title", ""), f"{e.get('title', '')} {(e.get('description') or '')[:400]}"):
        got = [name for name, rx in FIELD_TAGS if rx.search(text)]
        if got:
            return got
    return ["Other"]


def _region(e):
    import fetch_jobs
    place = fetch_jobs.place_text(e)
    if re.search(r"\bremote\b", place, re.I) and not fetch_jobs.NON_US_RE.search(place):
        return "Remote"
    if fetch_jobs.US_RE.search(place) and not (fetch_jobs.NON_US_RE.search(place) and not fetch_jobs.US_STRONG_RE.search(place)):
        return "U.S."
    return "Outside U.S." if place.strip() else "Not listed"


def _hours(e):
    for v in (e.get("posted"), e.get("first_seen"), e.get("added")):
        try:
            d = datetime.fromisoformat(v)
            d = d if d.tzinfo else d.astimezone()
            return max(0.0, (datetime.now().astimezone() - d).total_seconds() / 3600)
        except (TypeError, ValueError):
            continue
    return None


def match_pct(e):
    """(percent, rated): Claude's rating out of 100 when it has rated the job, else an estimate from the skills it shares
    with your master bank (fetch_jobs.profile_fit), marked as an estimate."""
    if e.get("fit") is not None:
        return (round(e["score"]) if e.get("score") is not None else round(e["fit"] * 10)), True
    return max(15, min(85, round(20 + 1.8 * float(e.get("fit_score") or 0)))), False


def browse_card(e, st=None, applied=None, docs=True):
    """One job for Browse jobs, New jobs, Find jobs and Saved: the card's fields plus every tag the filters use."""
    import fetch_jobs
    import tailor
    st = st or shortlist.settings()
    facts = fetch_jobs.work_facts(e)
    pct, rated = match_pct(e)
    fit = e.get("fit")
    return {"id": e["id"], "title": e.get("title", ""), "company": e.get("company", ""), "location": e.get("location", ""),
            "url": e.get("url", ""), "apply_url": e.get("apply_url", ""), "source": e.get("source", ""),
            "posted": e.get("posted"), "hours": _hours(e), "age_days": ledger.age_days(e.get("posted")),
            "fit": fit, "score": pct, "rated": rated, "why": e.get("fit_why", ""), "parts": e.get("parts"),
            "matched": e.get("matched") or e.get("matched_skills") or [], "missing": e.get("missing") or [],
            "kind": e.get("kind", ""), "workplace": _workplace(e), "pay": _pay(e), "saved": bool(e.get("saved")),
            "held": e.get("held") or "", "on_list": fit is not None and fit >= st["min_fit"] and not e.get("held"),
            "ready": bool(shortlist.ready_folder(e)) if fit is not None and fit >= st["min_fit"] else False,
            "board_only": bool(e.get("board_only")), "docs": _docs(tailor.folder_for(e)) if docs else None,
            "type": job_type(e), "fields": job_fields(e), "region": _region(e), "facts": facts, "season": season(e),
            "note": e.get("eligibility_note") or e.get("blocked") or "",
            "description": re.sub(r"\s+", " ", e.get("description") or "")[:300]}


def jobs_feed(limit=5000):
    """Every job the search found that you haven't applied to or passed on, best match first, each with its match
    rating (Claude's, or an estimate until Claude rates it) and the tags Browse jobs filters by: job type, field,
    region, hours since posting, CPT/OPT, citizenship, pay, workplace, company and where it was found. Nothing is
    hidden for you: the filters on the page decide what you see."""
    import tomllib
    pool, st = shortlist.load(), shortlist.settings()
    keep_days = float(tomllib.loads((ROOT / "config.toml").read_text()).get("browse", {}).get("max_age_days", 30))
    applied = ledger.index()
    out = []
    for e in pool.values():
        if e.get("taken") or e.get("removed") or e.get("blocked"):  # applied from the list / passed on / an apply proved it's not open to you
            continue
        if (ledger.age_days(e.get("posted")) or 0) > keep_days and not e.get("listed_at"):  # older than the search keeps
            continue  # (a GitHub list's listing stays while the list has it open)
        if ledger.in_index(applied, e.get("company", ""), e.get("title", ""), e.get("url", "")):
            continue
        out.append(browse_card(e, st, applied, docs=False))
    out.sort(key=lambda j: (j["score"] or 0, j.get("posted") or ""), reverse=True)
    return {"jobs": out[:limit], "min_fit": st["min_fit"], "total": len(out), "types": JOB_TYPES,
            "fields": [n for n, _ in FIELD_TAGS] + ["Other"]}


LEVEL_RE = [("Co-op", re.compile(r"\bco-?op\b", re.I)), ("Internship", re.compile(r"\bintern(ship)?s?\b", re.I))]
TYPE_RE = [("Part-time", re.compile(r"\bpart[- ]time\b", re.I)), ("Contract", re.compile(r"\bcontract(or)? (position|role)\b", re.I)),
           ("Full-time", re.compile(r"\bfull[- ]time\b|\b40 hours\b", re.I))]
FIELDS = [("Data Science / Analytics", re.compile(r"data scien|analytic|\banalyst\b|insights", re.I)),
          ("Machine Learning / AI", re.compile(r"machine learning|\bml\b|\bai\b|deep learning|\bllm|computer vision|\bnlp\b", re.I)),
          ("Data Engineering", re.compile(r"data (platform|engineer)|\betl\b|data pipeline", re.I)),
          ("Cloud / DevOps", re.compile(r"\bcloud\b|devops|\bsre\b|site reliability|infrastructure|platform engineer", re.I)),
          ("Solutions / Customer engineering", re.compile(r"solutions? (architect|engineer)|forward deployed|customer engineer", re.I)),
          ("Software Engineering", re.compile(r"software|back-?end|front-?end|full[- ]?stack|developer|\bswe\b|engineer", re.I))]


def _first(rules, text, default):
    return next((name for name, rx in rules if rx.search(text)), default)


def job_detail(job_id, read=True):
    """Everything the job details panel shows: the header, an At-a-glance list (level, type, workplace, field, pay),
    what the posting says about sponsorship, citizenship and pay, and the whole posting with its headings and bullets.
    read: a job that came without its posting text (the GitHub lists, career-ops) has it read now and kept."""
    import fetch_jobs
    import os
    import tailor
    pool = shortlist.load()
    e = pool.get(job_id)
    if not e:
        return None
    if read and len(e.get("description") or "") < 300 and os.environ.get("JH_NO_NETWORK") != "1":
        shortlist.describe(e)
        fresh = shortlist.load()  # something else may have changed the pool meanwhile: only the text is added
        if job_id in fresh and e.get("description"):
            fresh[job_id]["description"] = e["description"]
            shortlist.save(fresh)
    text = e.get("description") or ""
    facts = fetch_jobs.work_facts(e)
    facts.pop("citizens_only")
    title_text = f"{e.get('title', '')} {text[:400]}"
    glance = {"Level": _first(LEVEL_RE, e.get("title", ""), "Entry level"), "Type": _first(TYPE_RE, text, "Not stated"),
              "Workplace": _workplace(e), "Field": _first(FIELDS, e.get("title", ""), _first(FIELDS, title_text, "Other")),
              "Pay": facts["pay"]}
    applied = ledger.in_index(ledger.index(), e.get("company", ""), e.get("title", ""), e.get("url", ""))
    return {"id": e["id"], "title": e.get("title", ""), "company": e.get("company", ""), "location": e.get("location", ""),
            "url": e.get("url", ""), "apply_url": e.get("apply_url", ""), "source": e.get("source", ""), "posted": e.get("posted"),
            "age_days": ledger.age_days(e.get("posted")), "fit": e.get("fit"), "score": e.get("score"), "why": e.get("fit_why", ""),
            "parts": e.get("parts"), "matched": e.get("matched") or [], "missing": e.get("missing") or [],
            "saved": bool(e.get("saved")), "applied": bool(applied), "glance": glance, "facts": facts,
            "description": text, "docs": _docs(tailor.folder_for(e))}


def new_jobs(hours=None):  # hours: the New jobs slider, 1 to 24
    """The New jobs tab: matches posted within the last [watch] new_tab_hours (6), best score first, each with when it
    leaves the tab. A listing with only a posting day, or none (career-ops, the GitHub lists), counts from when Job
    Hunter first found it. Citizens-only, applied, passed and blocked jobs are left out, as in the job feed.
    Returns {"jobs", "hours", "unrated", "last_check", "every_minutes"}."""
    import fetch_jobs
    import tomllib
    from datetime import timedelta, timezone
    c = tomllib.loads((ROOT / "config.toml").read_text())
    w = c.get("watch", {})
    hours = max(1.0, min(24.0, float(hours or w.get("new_tab_hours", 6))))
    now = datetime.now(timezone.utc)
    pool, applied = shortlist.load(), ledger.index()

    def when(e):
        exact = e.get("posted") and not e.get("posted_estimated") and not e.get("posted_day_only")
        for v in ([e.get("posted")] if exact else []) + [e.get("first_seen"), e.get("added")]:
            try:
                d = datetime.fromisoformat(v)
                return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)), bool(exact and v == e.get("posted"))
            except (TypeError, ValueError):
                continue
        return None, False

    out, unrated = [], 0
    for e in pool.values():
        if e.get("taken") or e.get("removed") or e.get("blocked"):
            continue
        t, posted = when(e)
        if not t or not (-1 <= (now - t).total_seconds() / 3600 <= hours):
            continue
        if ledger.in_index(applied, e.get("company", ""), e.get("title", ""), e.get("url", "")):
            continue
        unrated += e.get("fit") is None
        out.append({**browse_card(e, docs=False), "posted": t.isoformat(), "age_days": (now - t).total_seconds() / 86400,
                    "hours": (now - t).total_seconds() / 3600, "leaves_at": (t + timedelta(hours=hours)).isoformat(),
                    "found_how": "posted" if posted else "found"})
    out.sort(key=lambda j: (j["score"] or 0, j["posted"]), reverse=True)
    try:
        last = json.loads((ROOT / "data" / "watch.json").read_text()).get("time")
    except Exception:
        last = None
    return {"jobs": out, "hours": hours, "unrated": unrated, "last_check": last,
            "every_minutes": int(w.get("every_minutes", 60))}


def applying(recent=6):
    """The Dashboard's Currently applying panel: the run going on now (its stage, the job and step it's on, how far
    through), the jobs waiting in the apply queue, and the run's latest steps. Light enough to ask every few seconds."""
    import progress
    run = progress.load() or {}
    active = progress.is_active(run)
    events = []
    try:
        with open(progress.FEED, "rb") as fh:
            fh.seek(0, 2)
            fh.seek(max(0, fh.tell() - 65536))
            tail = fh.read().decode(errors="replace").splitlines()[1:]
        for line in tail:
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if not run.get("started") or ev.get("t", "") >= run["started"]:
                events.append({"t": ev.get("t"), "stage": ev.get("stage"), "msg": ev.get("msg", ""), "level": ev.get("level", "info")})
    except OSError:
        pass
    stages = {k: {"status": v.get("status"), "summary": v.get("summary")} for k, v in (run.get("stages") or {}).items()}
    return {"active": active, "status": run.get("status"), "trigger": run.get("trigger"), "started": run.get("started"),
            "finished": run.get("finished"), "stage": run.get("stage"), "stages": stages, "current": run.get("current") or {},
            "counts": run.get("counts") or {}, "queue": queue(), "recent": events[-recent:]}


def apply_from_phone(ids):
    """The "Apply to these" button in a new-job alert: queue those jobs like your own Apply taps.
    Returns (queued, waiting)."""
    pool = shortlist.load()
    items = [{"url": pool[i].get("apply_url") or pool[i]["url"], "title": pool[i].get("title", ""),
              "company": pool[i].get("company", "")} for i in ids if i in pool]
    if not items:
        return 0, len(queue())
    added, waiting = enqueue(items)
    return added, waiting


def saved_jobs():
    """Your saved jobs, newest save first: every one you saved and haven't passed on, even once it's too old for your
    matches or rated below your list (they stay until you unsave them). Each says if you've applied already."""
    import fetch_jobs
    pool = shortlist.load()
    applied = ledger.index()
    out = []
    for e in pool.values():
        if not e.get("saved") or e.get("removed"):
            continue
        out.append({**browse_card(e, docs=False), "saved": True, "saved_at": e["saved"] if isinstance(e["saved"], str) else "",
                    "applied": ledger.in_index(applied, e.get("company", ""), e.get("title", ""), e.get("url", ""))})
    out.sort(key=lambda j: j["saved_at"], reverse=True)
    return {"jobs": out}


def careerops():
    """The Find jobs tab: whether career-ops is set up, what's waiting in it, what its last search found, and how many
    of its jobs are in your matches (rated or still waiting for a rating)."""
    import careerops as co
    st = co.status()
    pool = shortlist.load()
    mine = [e for e in pool.values() if e.get("source") == co.SOURCE and not e.get("removed")]
    st["in_matches"] = len(mine)
    st["unrated"] = sum(1 for e in mine if e.get("fit") is None)
    return st


def ashby():
    """The Find jobs tab's Ashby section: the company list, its last check, the last search, and how many of its jobs
    are in your matches."""
    import ashby_list
    st = ashby_list.status()
    mine = [e for e in shortlist.load().values() if e.get("source") == "Ashby" and not e.get("removed")]
    st["in_matches"], st["unrated"] = len(mine), sum(1 for e in mine if e.get("fit") is None)
    return st


def save_job(job_id, saved=True):
    pool = shortlist.load()
    if job_id not in pool:
        return False
    if saved:
        pool[job_id]["saved"] = datetime.now().astimezone().isoformat(timespec="minutes")
    else:
        pool[job_id].pop("saved", None)
    shortlist.save(pool)
    return True


def pass_job(job_id):
    """Pass: this match leaves your feed and list for good."""
    pool = shortlist.load()
    if job_id not in pool:
        return False
    pool[job_id]["removed"] = True
    shortlist.save(pool)
    shortlist.write_list(pool)
    return True


# ------------------------------------------------------------------------------------------------ apply queue

def queue():
    try:
        return json.loads(QUEUE.read_text())
    except Exception:
        return []


def _save_queue(q):
    QUEUE.parent.mkdir(exist_ok=True)
    tmp = QUEUE.with_suffix(".tmp")
    tmp.write_text(json.dumps(q, indent=1))
    tmp.replace(QUEUE)


def _format(item):
    """The resume format chosen in a job's details ("jake", "pro", ...), or "" for "let the AI choose"."""
    import formats
    f = str(item.get("format") or "").lower()
    return f if f in formats.FORMATS else ""


def enqueue(items, practice=False):
    """Add jobs to the apply queue (each {"url", "title", "company"}). A link already waiting isn't added twice.
    Returns (added, waiting)."""
    q = queue()
    have = {x["url"] for x in q}
    added = 0
    for it in items:
        url = str(it.get("url") or "").strip()
        if url in have and _format(it):  # already waiting: the format chosen last wins
            for x in q:
                if x["url"] == url:
                    x["format"] = _format(it)
        if not re.match(r"https?://", url) or url in have:
            continue
        q.append({"url": url, "title": str(it.get("title") or "")[:200], "company": str(it.get("company") or "")[:120],
                  "practice": bool(practice), "added": datetime.now().astimezone().isoformat(timespec="seconds"),
                  **({"format": fmt} if (fmt := _format(it)) else {})})
        have.add(url)
        added += 1
    _save_queue(q)
    return added, len(q)


def take_batch(n=10):
    """The next batch to apply to (same practice setting), removed from the queue."""
    q = queue()
    if not q:
        return [], False
    practice = q[0].get("practice", False)
    batch = [x for x in q if x.get("practice", False) == practice][:n]
    urls = {x["url"] for x in batch}
    _save_queue([x for x in q if x["url"] not in urls])
    return batch, practice


def unqueue(url=None):
    """Take one job (or, with no url, every job) off the queue."""
    _save_queue([x for x in queue() if url and x["url"] != url])
    return True


# ------------------------------------------------------------------------------------------------ resumes

def _pdf_text(path):
    try:
        import pdfplumber
        with pdfplumber.open(str(path)) as pdf:
            return "\n".join((p.extract_text() or "") for p in pdf.pages)
    except Exception:
        return ""


def _docs(d, m=None):
    """A tailored application folder's documents and scores, for the cards and the Profile screen (None: no resume)."""
    try:
        m = m or json.loads((d / "manifest.json").read_text())
    except Exception:
        return None
    if not m.get("resume_pdf") or not (d / m["resume_pdf"]).exists():
        return None
    cl = next(iter(d.glob("*_Cover_Letter.pdf")), None)
    head = (d / "notes.md").read_text().splitlines()[0] if (d / "notes.md").exists() else ""
    ats = re.search(r"ATS:\s*([\d.]+)%?\s*->\s*([\d.]+)%", head)
    return {"folder": d.name, "pdf": f"/files/applications/{d.name}/{m['resume_pdf']}",
            "cover": f"/files/applications/{d.name}/{cl.name}" if cl else "",
            "format": (re.search(r"Format:\s*([^(|]+)", head) or [None, ""])[1].strip(),
            "ats_before": float(ats.group(1)) if ats else None, "ats_after": float(ats.group(2)) if ats else None,
            "sent": (d / "submitted.flag").exists(), "held": (d / "hold.flag").exists(),
            "blocked": m.get("eligibility_reason", "not eligible") if m.get("eligibility") == "blocked" else "",
            "when": datetime.fromtimestamp(d.stat().st_mtime).astimezone().isoformat(timespec="minutes")}


def resumes():
    """Your own resumes (profiles) and every tailored resume and cover letter, newest first."""
    profiles = []
    for folder, label in RESUME_PROFILES:
        d = APPS / folder
        pdfs = sorted(d.glob("*.pdf"), key=lambda p: p.stat().st_mtime, reverse=True) if d.is_dir() else []
        want = [p for p in pdfs if ("2_Page" in p.name) == ("2 pages" in label)] if folder == "general_best_resume" else pdfs
        if want:
            p = want[0]
            profiles.append({"label": label, "pdf": f"/files/applications/{folder}/{p.name}", "name": p.name,
                             "tex": f"/files/applications/{folder}/{p.with_suffix('.tex').name}"
                             if p.with_suffix(".tex").exists() else ""})
    tailored = []
    for d in sorted((x for x in APPS.glob("*") if x.is_dir() and (x / "manifest.json").exists()),
                    key=lambda x: x.stat().st_mtime, reverse=True):
        try:
            m, j = json.loads((d / "manifest.json").read_text()), json.loads((d / "job.json").read_text())
        except Exception:
            continue
        docs = _docs(d, m)
        if docs:
            tailored.append({**docs, "company": j.get("company", ""), "title": j.get("title", "")})
        if len(tailored) >= 200:
            break
    return {"profiles": profiles, "tailored": tailored}


def resume_diff(folder, base=None):
    """What tailoring changed: the tailored resume's lines against your general resume, as + / − / = lines."""
    d = (APPS / folder).resolve()
    if d.parent != APPS.resolve() or not d.is_dir():
        raise ValueError("bad folder")
    try:
        m = json.loads((d / "manifest.json").read_text())
    except Exception:
        raise ValueError("this application has no tailored resume yet")
    new = (d / "resume.txt").read_text(errors="replace") if (d / "resume.txt").exists() else _pdf_text(d / m.get("resume_pdf", ""))
    base_pdf = None
    for p in resumes()["profiles"]:
        if base is None or p["label"] == base:
            base_pdf = ROOT / p["pdf"].removeprefix("/files/")
            break
    old = _pdf_text(base_pdf) if base_pdf else ""
    clean = lambda t: [re.sub(r"\s+", " ", x).strip() for x in t.splitlines() if x.strip()]
    lines = []
    for op in difflib.ndiff(clean(old), clean(new)):
        if op[0] in "+- ":
            lines.append({"op": {"+": "add", "-": "del", " ": "same"}[op[0]], "text": op[2:]})
    return {"lines": lines, "added": sum(x["op"] == "add" for x in lines),
            "removed": sum(x["op"] == "del" for x in lines), "base": base_pdf.name if base_pdf else ""}


# ------------------------------------------------------------------------------------------------ tracker

STAGES = [("applied", "Applied", ""), ("ghosted", "Ghosted", "no_reply"), ("interviewing", "Interviewing", "interview"),
          ("rejected", "Rejected", "rejected"), ("offer", "Offer", "offer")]
STAGE_OF = {resp: key for key, _, resp in STAGES}


def pipeline(months=6):
    """The tracker board: every application in the last `months` months, by stage, with the flow counts."""
    now = datetime.now().astimezone()
    mails = {}
    for m in inbox():
        if m.get("key"):
            mails[m["key"]] = mails.get(m["key"], 0) + 1
    cards = {k: [] for k, _, _ in STAGES}
    for e in sorted(ledger.load(), key=lambda e: e.get("applied_at", ""), reverse=True):
        try:
            when = datetime.fromisoformat(e["applied_at"])
        except Exception:
            continue
        if months and (now - when).days > months * 31:
            continue
        stage = STAGE_OF.get(e.get("response") or "", "applied")
        cards[stage].append({"key": e.get("key"), "company": e.get("company", ""), "title": e.get("title", ""),
                             "url": e.get("url", ""), "date": e["applied_at"][:10], "by": e.get("by", ""),
                             "resume": e.get("resume"), "emails": mails.get(e.get("key"), 0)})
    total = sum(len(v) for v in cards.values())
    return {"stages": [{"key": k, "label": label, "response": resp, "cards": cards[k]} for k, label, resp in STAGES],
            "total": total, "waiting": len(cards["applied"])}


def add_application(company, title, url="", date="", status="Applied", note="added by you"):
    company, title = (company or "").strip(), (title or "").strip()
    if not company or not title:
        raise ValueError("Company and job title are both needed")
    if ledger.has_applied(company, title, url):
        raise ValueError("That application is already in your tracker")
    try:
        when = datetime.fromisoformat((date or "").strip()[:10] + "T12:00:00") if date else datetime.now()
    except ValueError:
        raise ValueError("Write the date like 2026-12-05")
    slug = re.sub(r"[^a-z0-9]+", "-", f"{company} {title}".lower()).strip("-")[:60]
    ledger.record(APPS / f"manual_{slug}", {"company": company, "title": title, "url": url, "source": "Added by you"},
                  by="manual", note=note, applied_at=when)
    resp = ledger.CSV_RESPONSE.get((status or "").strip().lower(), "")
    if resp:
        ledger.set_response(ledger.job_key(company, title), resp)
    return True


def import_tracker_csv(data: bytes, by="tsenta"):
    with tempfile.NamedTemporaryFile("wb", suffix=".csv", delete=False) as fh:
        fh.write(data)
        path = fh.name
    try:
        return ledger.import_csv(path, by=by, note="imported from a tracker CSV")
    finally:
        Path(path).unlink(missing_ok=True)


def export_tracker_csv(everything=True) -> str:
    with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False) as fh:
        path = fh.name
    try:
        ledger.export_csv(path, skip_by=() if everything else ("tsenta",))
        return Path(path).read_text(encoding="utf-8")
    finally:
        Path(path).unlink(missing_ok=True)


# ------------------------------------------------------------------------------------------------ inbox (pasted)

CATEGORIES = [  # (category, pattern), first match wins
    ("Offer", r"\boffer (letter|of employment)|pleased to offer|extend (you )?an offer"),
    ("Rejection", r"not (be )?moving forward|other candidates|unfortunately|not selected|decided not to|position has been filled"),
    ("Interview", r"\binterview|schedule (a )?(call|time|chat)|phone screen|availability for"),
    ("Assessment", r"\bassessment|coding challenge|hackerrank|codesignal|take-home|online test"),
    ("Verification", r"verification code|verify your (email|account)|one-time (pass)?code"),
    ("Recruiter", r"\brecruiter|talent (partner|acquisition)|reaching out|came across your profile"),
    ("Applied", r"application (received|submitted)|thank you for (applying|your (interest|application))|we received your application"),
    ("Reminder", r"reminder|don'?t forget|complete your application"),
]
STATUS_FROM = {"Offer": "offer", "Rejection": "rejected", "Interview": "interview"}


def inbox():
    try:
        return json.loads(INBOX.read_text())
    except Exception:
        return []


def classify(text):
    for cat, pat in CATEGORIES:
        if re.search(pat, text, re.I):
            return cat
    return "Other"


def _match_application(text):
    """The application this email is about: the company named in it (longest name first), else None."""
    low = text.lower()
    best = None
    for e in ledger.load():
        c = (e.get("company") or "").strip()
        words = [w for w in ledger.name_words(c)] or ([c.lower()] if c else [])
        if any(re.search(rf"\b{re.escape(w)}\b", low) for w in words):
            if best is None or len(c) > len(best.get("company", "")):
                best = e
    return best


def paste_email(text, apply_status=True):
    """File an email you pasted: its category, the application it's about, and (Rejection / Interview / Offer)
    that application's stage. Never reads any mailbox."""
    text = (text or "").strip()
    if len(text) < 20:
        raise ValueError("Paste the whole email (sender, subject and message)")
    first = next((x for x in text.splitlines() if x.strip()), "")
    subject = next((x.split(":", 1)[1].strip() for x in text.splitlines() if x.lower().startswith("subject:")), first[:120])
    sender = next((x.split(":", 1)[1].strip() for x in text.splitlines() if x.lower().startswith("from:")), "")
    cat = classify(text)
    app = _match_application(text)
    msg = {"id": datetime.now().strftime("%Y%m%d%H%M%S%f"), "at": datetime.now().astimezone().isoformat(timespec="minutes"),
           "from": sender[:120], "subject": subject[:200], "category": cat, "text": text[:20000],
           "company": app.get("company") if app else "", "key": app.get("key") if app else "", "status_set": ""}
    if app and apply_status and cat in STATUS_FROM:
        ledger.set_response(app["key"], STATUS_FROM[cat])
        msg["status_set"] = STATUS_FROM[cat]
    msgs = [msg] + inbox()
    INBOX.parent.mkdir(exist_ok=True)
    INBOX.write_text(json.dumps(msgs[:500], indent=1))
    return msg


def delete_email(msg_id):
    msgs = [m for m in inbox() if m.get("id") != msg_id]
    INBOX.write_text(json.dumps(msgs, indent=1))
    return True


# ------------------------------------------------------------------------------------------------ networking

def companies():
    """Companies you've applied to, most applications first, with their applications and public search links."""
    by = {}
    for e in ledger.load():
        c = (e.get("company") or "").strip()
        if c:
            by.setdefault(c, []).append(e)
    out = []
    for c, es in by.items():
        q = urllib.parse.quote_plus
        out.append({"company": c, "count": len(es),
                    "applications": [{"title": e.get("title", ""), "date": (e.get("applied_at") or "")[:10],
                                      "stage": STAGE_OF.get(e.get("response") or "", "applied"), "url": e.get("url", ""),
                                      "key": e.get("key")} for e in sorted(es, key=lambda e: e.get("applied_at", ""), reverse=True)],
                    "links": {"LinkedIn": f"https://www.linkedin.com/search/results/companies/?keywords={q(c)}",
                              "People": f"https://www.linkedin.com/search/results/people/?keywords={q(c + ' recruiter university')}",
                              "Alumni": f"https://www.linkedin.com/search/results/people/?keywords={q(c + ' Example State')}",
                              "Careers": f"https://www.google.com/search?q={q(c + ' careers internships')}",
                              "News": f"https://news.google.com/search?q={q(c)}"}})
    out.sort(key=lambda x: (-x["count"], x["company"].lower()))
    return out


OUTREACH_PROMPT = """Write a short LinkedIn connection note (under 280 characters) and a short follow-up email (under 120
words) from {name} to a recruiter or engineer at {company}, about the application for "{title}". Use only facts from
the applicant summary below; no invented details, no flattery, plain friendly words, no em dashes. Return JSON:
{{"note": "...", "email": "..."}}

Applicant summary:
{about}
"""


def outreach(company, title=""):
    """A connection note and a follow-up email for a company, drafted by Claude from your own details only."""
    import assistant
    import me
    if not assistant.backend():
        raise ValueError("No Claude available: add an API key, or sign in to Claude Code")
    prompt = OUTREACH_PROMPT.format(name=me.name(), company=company, title=title or "an internship", about=me.about())
    if assistant.backend() == "api":
        out, err = assistant.ask_text(prompt, shortlist.MODELS.get("sonnet"))
    else:
        out, err = shortlist._ask(prompt, shortlist.settings(), shortlist.cfg())
    if err:
        raise ValueError(err)
    d = assistant._parse(out) or {}
    if not d.get("note") and not d.get("email"):
        raise ValueError("Claude's draft didn't come back in the right shape; try again")
    return {"note": str(d.get("note", ""))[:600], "email": str(d.get("email", ""))[:2000]}


# ------------------------------------------------------------------------------------------------ auto apply

def auto_apply():
    """What applies by itself, and when: the top list's apply times and daily cap, the new-internship check, the
    filters each one uses ("lanes")."""
    import tomllib
    import watch
    c = tomllib.loads((ROOT / "config.toml").read_text())
    st, w = shortlist.settings(c), watch.status()
    n, sent, left = shortlist.quota(st=st)
    a = c.get("auto_apply", {})
    s = c.get("search", {})
    lanes = [{"name": "Top list", "on": shortlist.installed(),
              "detail": f"rated {st['min_fit']:g}/10 or better · U.S. · posted within {st['max_age_days']:g} days",
              "searches": s.get("searches", [])[:12]},
             {"name": "New internships", "on": w["on"],
              "detail": f"posted in the last {w['fresh_hours']:g} h · rated {st['min_fit']:g}/10 or better · "
                        + {"prepare": "resume ready, waits for your OK", "list": "added to the top list",
                           "notify": "alert only"}[w["on_new"]],
              "every": w["every_minutes"]}]
    return {"lanes": lanes, "times": st["times"], "refresh_at": st["refresh_at"], "per_day": st["per_day"],
            "max_submits": a.get("max_submits_per_day"), "sent_today": sent, "next": n, "times_left": left,
            "mode": a.get("mode", "off"), "list_on": shortlist.installed(), "watch": w,
            "approval": c.get("approval", {}).get("mode", "auto"), "min_fit": st["min_fit"]}
