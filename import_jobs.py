#!/usr/bin/env python3
"""
Jobs you bring yourself: one or more pasted links, or a spreadsheet of jobs. Tailors and applies to each.

    python import_jobs.py <link> [<link> ...]          job links
    python import_jobs.py --file jobs.xlsx             a spreadsheet (.xlsx or .csv): one row per job, a link in any column
    python import_jobs.py <Google Sheets link>          a Google Sheet shared as "Anyone with the link can view"
      --watch      apply in a visible browser window; when it needs you, it waits while you finish it there
      --practice   fill every form but don't submit
      --nightly    run by run.sh for "Save for tonight's run": follows your apply mode (Wait / Practice / Submit)

Each job is read from Greenhouse / Lever / Ashby (their public APIs) or from the posting page itself (its
schema.org JobPosting data, else the page text). Then the same rules as the nightly search apply: eligibility
(screen), never twice (ledger), posted within max_age_days, U.S. location. Your keyword and title filters don't:
you picked these jobs. A spreadsheet is ranked against your profile and only the best [selection] top_n are kept.
"""
import concurrent.futures
import csv
import hashlib
import io
import json
import re
import sys
import tomllib
import urllib.parse
import urllib.request
import zipfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

import fetch_jobs as F
import ledger
import notify
import progress

ROOT = Path(__file__).resolve().parent
APPS = ROOT / "applications"
MAX_ROWS = 300
BROWSER_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15"

GH_RE = re.compile(r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?:embed/job_app\?for=)?([\w-]+)/jobs/(\d+)", re.I)
LEVER_RE = re.compile(r"jobs\.lever\.co/([\w.-]+)/([0-9a-f]{8}-[0-9a-f-]{27})", re.I)
ASHBY_RE = re.compile(r"jobs\.ashbyhq\.com/([\w.%-]+)/([0-9a-f]{8}-[0-9a-f-]{27})", re.I)
SHEET_RE = re.compile(r"docs\.google\.com/spreadsheets/d/([\w-]+)", re.I)
URL_RE = re.compile(r"https?://[^\s\"'<>,]+", re.I)
# Job sites where applying needs you signed in: Job Hunter never signs in for you, so these are left out.
LOGIN_SITE_RE = re.compile(r"(^|\.)(linkedin\.com|wellfound\.com|angel\.co|ycombinator\.com|workatastartup\.com|"
                           r"indeed\.com|glassdoor\.com|joinhandshake\.com)$", re.I)


def needs_login(url):
    """Matched on the site's name only ("jobs.ashbyhq.com/handshake/..." is a normal Ashby posting)."""
    return bool(LOGIN_SITE_RE.search(urllib.parse.urlparse(url).netloc.split(":")[0]))
JOBBY_RE = re.compile(r"job|career|apply|posting|position|opening|greenhouse|lever\.co|ashbyhq|workday|smartrecruiters", re.I)


# ---------------------------------------------------------------- reading one job
def fetch_bytes(url, limit=3_000_000):
    req = urllib.request.Request(url, headers={"User-Agent": BROWSER_UA, "Accept": "text/html,application/json,*/*"})
    with urllib.request.urlopen(req, timeout=40, context=F.SSL_CTX) as r:
        return r.read(limit)


def fetch_text(url):
    return fetch_bytes(url).decode("utf-8", errors="replace")


def _jsonld_postings(page):
    out = []
    for raw in re.findall(r"<script[^>]+application/ld\+json[^>]*>(.*?)</script>", page, re.S | re.I):
        try:
            d = json.loads(raw.strip())
        except Exception:
            continue
        stack = d if isinstance(d, list) else [d]
        while stack:
            x = stack.pop()
            if isinstance(x, dict):
                t = x.get("@type")
                if t == "JobPosting" or (isinstance(t, list) and "JobPosting" in t):
                    out.append(x)
                stack.extend(v for v in x.values() if isinstance(v, (dict, list)))
            elif isinstance(x, list):
                stack.extend(x)
    return out


def _place(loc):
    if isinstance(loc, list):
        return "; ".join(p for p in (_place(x) for x in loc) if p)
    if not isinstance(loc, dict):
        return str(loc or "")
    a = loc.get("address", loc)
    if isinstance(a, str):
        return a
    parts = [a.get("addressLocality"), a.get("addressRegion"), a.get("addressCountry")]
    parts = [p.get("name") if isinstance(p, dict) else p for p in parts]
    return ", ".join(p for p in parts if p)


GH_JID_RE = re.compile(r"[?&]gh_jid=(\d{5,})", re.I)
GH_TOKEN_RE = re.compile(r"greenhouse\.io/embed/job_app\?(?![^#]*\bfor=)[^#]*\btoken=(\d{5,})", re.I)  # no board name in it
HOST_NOISE = {"www", "careers", "career", "jobs", "job", "boards", "apply", "work", "join", "com", "io", "co", "ai", "org",
              "net", "us", "app", "hire", "talent"}


def greenhouse_job(b, jid, url, hint):
    d = F.get_json(f"https://boards-api.greenhouse.io/v1/boards/{b}/jobs/{jid}")
    return F.job("Greenhouse", d.get("company_name") or hint.get("company") or b, d.get("title"),
                 (d.get("location") or {}).get("name"), d.get("absolute_url") or url,
                 F.to_dt(d.get("first_published") or d.get("updated_at")),
                 F.html.unescape(d.get("content") or ""), apply_url=f"https://job-boards.greenhouse.io/{b}/jobs/{jid}")


def gh_jid_job(url, jid, hint):
    """A company careers page with Greenhouse's ?gh_jid=<id> (wing.com/careers/...?gh_jid=...), which may only draw
    itself in a browser: the Greenhouse API knows the job under its board's name, so try the likely ones (named on the
    page, the site's own name, the company's, boards already known for it). A wrong name gets a 404, never another job."""
    names = []
    try:
        page = fetch_text(url)
        names += [x.lower() for x in F.BOARD_PATTERNS["greenhouse"].findall(page) if x.lower() not in F.BOARD_SKIP]
        t = re.search(r"<title[^>]*>[^<]*\bat ([^<|]+?)\s*(?:\||</title>)", page, re.I)  # "Job Application for ... at Databricks"
        if t:
            names.append(F.company_key(F.html.unescape(t.group(1))))
    except Exception:
        pass
    host = [x for x in re.split(r"[.-]", (urllib.parse.urlparse(url).hostname or "").lower()) if x not in HOST_NOISE]
    names += host + ["".join(host)] + [F.company_key(hint.get("company", ""))]
    keys = {F.company_key(n) for n in names if n}
    names += [b for b in F.load_boards().get("greenhouse", {}) if F.company_key(b) in keys]
    for b in dict.fromkeys(n for n in names if n and re.fullmatch(r"[a-z0-9_-]+", n)):
        try:
            return greenhouse_job(b, jid, url, hint)
        except Exception:
            continue
    return None


def resolve(url, hint=None):
    """A job dict for this link, or None if nothing could be read. hint: values from a spreadsheet row."""
    hint = hint or {}
    try:
        m = GH_RE.search(url)
        if m:
            return greenhouse_job(*m.groups(), url, hint)
        m = GH_JID_RE.search(url) or GH_TOKEN_RE.search(url)
        if m:
            got = gh_jid_job(url, m.group(1), hint)
            if got:
                return got
        m = LEVER_RE.search(url)
        if m:
            c, jid = m.groups()
            d = F.get_json(f"https://api.lever.co/v0/postings/{c}/{jid}")
            desc = (d.get("descriptionPlain") or "") + "\n" + "\n".join(
                f"{x.get('text', '')}\n{F.strip_html(x.get('content', ''))}" for x in d.get("lists") or [])
            return F.job("Lever", hint.get("company") or c, d.get("text"), (d.get("categories") or {}).get("location"),
                         d.get("hostedUrl") or url, F.to_dt(d.get("createdAt")), desc, d.get("applyUrl"))
        m = ASHBY_RE.search(url)
        if m:
            o, jid = m.groups()
            d = F.get_json(f"https://api.ashbyhq.com/posting-api/job-board/{o}")
            company = hint.get("company") or urllib.parse.unquote(o)
            if re.fullmatch(r"[0-9a-f]{8}-[0-9a-f-]{27}", o, re.I) and not hint.get("company"):
                try:  # the board's address is an id, not a name: the posting page names the company
                    posts = _jsonld_postings(fetch_text(url))
                    org = (posts[0].get("hiringOrganization") or {}) if posts else {}
                    company = (org.get("name") if isinstance(org, dict) else org) or company
                except Exception:
                    pass
            for x in d.get("jobs", []):
                if x.get("id") == jid or jid in (x.get("jobUrl") or ""):
                    if re.fullmatch(r"[0-9a-f]{8}-[0-9a-f-]{27}", company, re.I):  # still an id: "Shield AI is a ..."
                        m2 = re.search(r"\b([A-Z][\w&.'-]*(?: [A-Z][\w&.'-]*){0,3}) (?:is|was) (?:a|an|the)\b",
                                       (x.get("descriptionPlain") or "")[:400])
                        company = m2.group(1) if m2 else "the company"
                    return F.job("Ashby", company, x.get("title"), x.get("location"),
                                 x.get("jobUrl") or url, F.to_dt(x.get("publishedAt")), x.get("descriptionPlain", ""),
                                 x.get("applyUrl"))
        page = fetch_text(url)
    except Exception:
        page = ""
    if page:
        # a company careers page that embeds its Greenhouse / Lever / Ashby posting: read that instead
        for rx in (GH_RE, LEVER_RE, ASHBY_RE):
            m = rx.search(page)
            if m and not rx.search(url):
                got = resolve("https://" + m.group(0), hint)
                if got:
                    return got
        posts = _jsonld_postings(page)
        if posts:
            p = posts[0]
            org = p.get("hiringOrganization") or {}
            loc = _place(p.get("jobLocation"))
            if not loc and str(p.get("jobLocationType", "")).upper() == "TELECOMMUTE":
                req = _place(p.get("applicantLocationRequirements")) or ""
                loc = f"Remote - {req}" if req else "Remote"
            return F.job("Your link", (org.get("name") if isinstance(org, dict) else org) or hint.get("company")
                         or urllib.parse.urlparse(url).netloc, p.get("title") or hint.get("title"),
                         loc or hint.get("location"), url, F.to_dt(p.get("datePosted")) or F.to_dt(hint.get("posted")),
                         p.get("description") or "")
        title = re.search(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)', page, re.I) or \
            re.search(r"<title[^>]*>(.*?)</title>", page, re.S | re.I)
        site = re.search(r'<meta[^>]+property=["\']og:site_name["\'][^>]+content=["\']([^"\']+)', page, re.I)
        body = re.sub(r"<(script|style|nav|header|footer)[^>]*>.*?</\1>", " ", page, flags=re.S | re.I)
        text = re.sub(r"\s+\n", "\n", F.strip_html(body))
        if hint.get("title") or title:
            return F.job("Your link", hint.get("company") or (site.group(1) if site else urllib.parse.urlparse(url).netloc),
                         hint.get("title") or F.html.unescape(title.group(1)).strip(), hint.get("location"), url,
                         F.to_dt(hint.get("posted")), text)
    if hint.get("title"):  # couldn't open the page: the resume skill will try the link itself
        return F.job("Your list", hint.get("company"), hint.get("title"), hint.get("location"), url, F.to_dt(hint.get("posted")))
    return None


# ---------------------------------------------------------------- reading a spreadsheet
def _xlsx_rows(data):
    """Rows of the first sheet of an .xlsx."""
    tables = _xlsx_tables(data)
    return tables[0] if tables else []


def _xlsx_tables(data):
    """Rows of every sheet (tab) of an .xlsx, in tab order: cells as text, and a link hidden behind a cell's text
    ("Apply →") is added to that cell's text."""
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
          "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}
    z = zipfile.ZipFile(io.BytesIO(data))
    names = z.namelist()
    shared = []
    if "xl/sharedStrings.xml" in names:
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", ns):
            shared.append("".join(t.text or "" for t in si.iter(f"{{{ns['m']}}}t")))
    sheets = sorted((n for n in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)),
                    key=lambda n: int(re.search(r"(\d+)\.xml$", n).group(1)))
    return [_xlsx_sheet(z, names, ns, shared, sh) for sh in sheets]


def _xlsx_sheet(z, names, ns, shared, sheet):
    root = ET.fromstring(z.read(sheet))
    links = {}
    rels_name = sheet.replace("worksheets/", "worksheets/_rels/") + ".rels"
    if rels_name in names:
        rels = {r.get("Id"): r.get("Target") for r in ET.fromstring(z.read(rels_name))}
        for h in root.iter(f"{{{ns['m']}}}hyperlink"):
            target = rels.get(h.get(f"{{{ns['r']}}}id"))
            if target:
                links[h.get("ref")] = target
    rows = []
    for row in root.iter(f"{{{ns['m']}}}row"):
        cells = {}
        for c in row.findall("m:c", ns):
            ref, t = c.get("r", ""), c.get("t")
            v = c.find("m:v", ns)
            if t == "s" and v is not None:
                val = shared[int(v.text)]
            elif t == "inlineStr":
                val = "".join(x.text or "" for x in c.iter(f"{{{ns['m']}}}t"))
            else:
                val = v.text if v is not None else ""
            if ref in links:
                val = f"{val} {links[ref]}".strip()
            col = re.match(r"[A-Z]+", ref).group(0) if ref else str(len(cells))
            cells[col] = val or ""
        if cells:
            cols = sorted(cells, key=lambda k: (len(k), k))
            rows.append([cells[k] for k in cols])
    return rows


def sheet_rows(source):
    """Rows of the first tab (see sheet_tables)."""
    return sheet_tables(source)[0]


def sheet_tables(source):
    """Rows of every tab from an .xlsx / .csv file path, or a Google Sheets link. Google Sheets are downloaded
    as Excel: its plain-text (CSV) download drops links hidden behind text like "Apply →"."""
    m = SHEET_RE.search(source)
    if m:
        base = f"https://docs.google.com/spreadsheets/d/{m.group(1)}/export"
        private = ValueError("Google wouldn't share that sheet. In Google Sheets: Share → General access → "
                             "Anyone with the link → Viewer, then try again.")
        try:
            data = fetch_bytes(f"{base}?format=xlsx", limit=25_000_000)
        except Exception:
            data = b""
        if data[:2] == b"PK":  # an .xlsx is a zip file
            return _xlsx_tables(data)
        if data.lstrip()[:1] == b"<":
            raise private
        gid = re.search(r"gid=(\d+)", source)
        text = fetch_text(f"{base}?format=csv" + (f"&gid={gid.group(1)}" if gid else ""))
        if text.lstrip().startswith("<"):
            raise private
        return [list(csv.reader(io.StringIO(text)))]
    p = Path(source)
    if p.suffix.lower() not in (".xlsx", ".csv"):
        raise ValueError(f"{p.name}: use an .xlsx or .csv file (in Excel or Numbers: File → Save As / Export)")
    data = p.read_bytes()
    if p.suffix.lower() == ".xlsx":
        return _xlsx_tables(data)
    return [list(csv.reader(io.StringIO(data.decode("utf-8-sig", errors="replace"))))]


COLS = {"title": r"title|role|position|job( name)?$", "company": r"company|employer|organi[sz]ation",
        "location": r"location|city|where|office", "posted": r"date|posted|added"}


def row_jobs(rows):
    """[(url, hint)] from spreadsheet rows: a header row (if any) names the columns; the link can be in any cell."""
    if not rows:
        return []
    head = [c.strip().lower() for c in rows[0]]
    has_head = not any(URL_RE.search(c) for c in rows[0]) and any(
        re.search(rx, h) for h in head for rx in COLS.values())
    idx = {k: next((i for i, h in enumerate(head) if re.search(rx, h)), None) for k, rx in COLS.items()} if has_head else {}
    out = []
    for r in rows[1 if has_head else 0:][:MAX_ROWS]:
        urls = [u.rstrip(").]") for c in r for u in URL_RE.findall(c or "")]
        if not urls:
            continue
        url = next((u for u in urls if GH_RE.search(u) or LEVER_RE.search(u) or ASHBY_RE.search(u)), None) or \
            next((u for u in urls if JOBBY_RE.search(u)), urls[0])
        cell = lambda k: (r[idx[k]].strip() if idx.get(k) is not None and idx[k] < len(r) else "")
        hint = {k: cell(k) for k in COLS}
        hint = {k: (URL_RE.sub("", v).strip() if k != "posted" else v) for k, v in hint.items()}
        out.append((url, hint))
    return out


# ---------------------------------------------------------------- the same checks as the nightly search
def prepare(jobs, cfg, rank, anyway=False):
    """(picked, skipped). skipped: [(job, reason)]. rank (a spreadsheet or tonight's list): also your nightly
    title filters (intern / co-op, no senior titles) and only the best [selection] top_n.
    anyway (your own Apply tap on the dashboard): only the checks it never skips (never twice, account-wall sites,
    U.S. citizenship / clearance / export control, fetch_jobs.hard_stop); age, place, sponsorship, degree and dates
    don't hold it back."""
    s, sel = cfg["search"], cfg.get("selection", {})
    max_days = float(s.get("max_age_days", 5))
    applied = ledger.index()
    now = datetime.now(timezone.utc).isoformat()
    picked, skipped, keys = [], [], set()
    pats = [re.compile(rf"\b{re.escape(k.lower())}(s|es|ship|ships)?\b") for k in s.get("keywords", [])]
    for j in jobs:
        j["id"] = hashlib.sha1(j["url"].strip().lower().encode()).hexdigest()
        key, pid = F.same_job_key(j), ledger.posting_id(j["url"])
        if key in keys or (pid and pid in keys):
            continue
        keys.update(x for x in (key, pid) if x)
        if rank and F.too_early(j["title"], s):
            skipped.append((j, f"starts {F.too_early(j['title'], s)}, before you're available")); continue
        if ledger.in_index(applied, j["company"], j["title"], j["url"]):
            skipped.append((j, "already applied")); continue
        if anyway and not rank:
            why = F.hard_stop(j, cfg)
            if why:
                skipped.append((j, why)); continue
            if not j.get("posted"):
                j["posted"], j["posted_estimated"] = now, True
            j["anyway"] = True
        elif rank and F.title_reason(j["title"], s):
            skipped.append((j, F.title_reason(j["title"], s))); continue
        if not j.get("anyway"):
            if j.get("posted"):
                age = ledger.age_days(j["posted"])
                if age is not None and age > max_days:
                    skipped.append((j, f"posted {age:.0f} days ago (limit {max_days:.0f})")); continue
            else:
                j["posted"], j["posted_estimated"] = now, True
            if not F.location_ok(F.place_text(j), s, allow_blank=True):
                skipped.append((j, f"outside the U.S. ({j['location']})")); continue
            why = F.screen(j, cfg)
            if why:
                skipped.append((j, why)); continue
        blob = f"{j['title']} {j['description']}".lower()
        j["score"] = sum(3 for p in pats if p.search(j["title"].lower())) + sum(1 for p in pats if p.search(blob))
        j["fit_score"], j["matched_skills"] = F.profile_fit(j, sel)
        j["kind"] = "research" if F.RESEARCH_RE.search(j["title"]) else "technical"
        picked.append(j)
    if rank:
        top_n, max_research = int(sel.get("top_n", 20)), int(sel.get("max_research", 5))
        last = sel.get("human_check_sites_last", True)  # sites that block automated browsers go after the rest
        proven = ledger.proven_sites() if sel.get("proven_sites_first", True) else {}  # sites where it has worked go first
        picked.sort(key=lambda j: (not (last and F.human_check_site(j)), ledger.on_proven_site(j, proven), j["fit_score"],
                                   j["posted"] or ""), reverse=True)
        keep, n_research = [], 0
        for j in picked:
            if j["kind"] == "research" and n_research >= max_research:
                skipped.append((j, f"research limit ({max_research}) reached")); continue
            if len(keep) >= top_n:
                skipped.append((j, f"not in your top {top_n}")); continue
            keep.append(j)
            n_research += j["kind"] == "research"
        picked = keep
    return picked, skipped


def gather(links, files, cfg=None):
    """Jobs from links (job postings or Google Sheets) and spreadsheet files.
    Returns (jobs, problems, from_sheet, skipped) where skipped are rows left out before reading their pages."""
    todo, problems, from_sheet, skipped, seen = [], [], False, [], set()
    s = (cfg or {}).get("search", {})
    for src in files + [l for l in links if SHEET_RE.search(l)]:
        name = "Google Sheet" if SHEET_RE.search(src) else Path(src).name.split("-", 2)[-1]
        try:
            tables = sheet_tables(src)
        except Exception as e:
            problems.append(str(e)); continue
        from_sheet = True
        rows = [t for table in tables for t in row_jobs(table)]
        if not rows:
            problems.append(f"{name}: no job links found (put each job's link in a cell, or behind its text)")
        n_before = len(todo)
        for url, hint in rows:
            key = url.lower().rstrip("/")
            if key in seen:
                continue  # the same job on another tab
            seen.add(key)
            stub = F.job("Your list", hint.get("company"), hint.get("title"), hint.get("location"), url)
            if needs_login(url):
                skipped.append((stub, f"{urllib.parse.urlparse(url).netloc.removeprefix('www.')} needs you signed in to apply"))
            elif hint.get("title") and s and F.title_reason(hint["title"], s):
                skipped.append((stub, F.title_reason(hint["title"], s)))
            else:
                todo.append((url, hint))
        progress.event("find", f"{name}: {len(seen)} jobs on {len(tables)} tab(s); {len(todo) - n_before} worth reading")
    for l in links:
        if SHEET_RE.search(l):
            continue
        if needs_login(l):
            skipped.append((F.job("Your link", urllib.parse.urlparse(l).netloc, l, "", l),
                            "this site needs you signed in to apply: open it and apply yourself"))
        else:
            todo.append((l, {}))
    progress.event("find", f"Reading {len(todo)} job page(s)")
    with concurrent.futures.ThreadPoolExecutor(8) as ex:
        results = list(ex.map(lambda t: (t[0], resolve(*t)), todo))
    jobs = []
    for url, j in results:
        if j and j["title"]:
            jobs.append(j)
        else:
            problems.append(f"couldn't read a job at {url}")
    return jobs, problems, from_sheet, skipped


# ---------------------------------------------------------------- a request in your own words
NUMBERS = {"one": 1, "single": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
           "nine": 9, "ten": 10, "fifteen": 15, "twenty": 20}
ROLES = [  # (what you'd say, how to spot it in your message, what the job must mention)
    ("software engineering", r"software (engineer|developer|development)|\bswe\b|\bsde\b", ["software"]),
    ("data science", r"data scien", ["data scien"]),
    ("data engineering", r"data engineer", ["data engineer"]),
    ("data analytics", r"data analy|analytics", ["analy"]),
    ("machine learning", r"machine learning|\bml\b", ["machine learning", "ml "]),
    ("AI", r"\bai\b|artificial intelligence|\bllm", ["ai ", "artificial intelligence", "llm"]),
    ("backend", r"back[- ]?end", ["backend", "back-end", "back end"]),
    ("frontend", r"front[- ]?end", ["frontend", "front-end", "front end"]),
    ("full stack", r"full[- ]?stack", ["full stack", "full-stack", "fullstack"]),
    ("cloud", r"\bcloud|devops|\bsre\b|infrastructure", ["cloud", "devops", "infrastructure"]),
    ("security", r"security|cyber", ["security"]),
    ("mobile", r"mobile|\bios\b|android", ["mobile", "ios", "android"]),
    ("research", r"research", ["research"]),
    ("solutions architecture", r"solutions? (architect|engineer)", ["solutions"]),
]
PLACE_STOP = r"(practice|mode|tonight|today|now|the|my|a|an|for|and|only|please|real|test)"


def parse_request(text, cfg):
    """What a message like "search for a data science internship in Boston and apply to only 1" asks for.
    Understood without Claude, so it's free and predictable; the dashboard shows it to you before starting."""
    t = " " + (text or "").lower().strip() + " "
    m = re.search(r"(?<![\w$.])(\d{1,2})(?![\w.%/-])(?!\s*(am|pm|days?|hours?|hrs?|years?|yrs?|weeks?|months?|k)\b)", t)
    words = re.search(r"\b(" + "|".join(NUMBERS) + r")\b", t)
    if m:
        n = int(m.group(1))
    elif words:
        n = NUMBERS[words.group(1)]
    elif re.search(r"\b(a|an)\s+(\w+\s+){0,3}(internship|co-?op|job|role|position|application)\b", t):
        n = 1
    else:
        n = int(cfg["search"].get("top_n_to_tailor", 20))
    n = max(1, min(n, 20))
    roles = [(label, terms) for label, rx, terms in ROLES if re.search(rx, t)]
    place = ""
    pm = re.search(r"\b(?:in|near|around)\s+([a-z][a-z .]{1,30}?)(?=\s+(?:and|for|only|please|tonight|today|now|with|then|"
                   r"apply|practice)\b|[,.!?]|\s*$)", t)
    if pm and not re.fullmatch(PLACE_STOP + r"( " + PLACE_STOP + r")*", pm.group(1).strip()):
        cand = re.sub(r",?\s+[a-z]{2}$", "", pm.group(1).strip().rstrip(","))  # "seattle wa" -> "seattle"
        if cand == "remote" or F.US_RE.search(cand) or F.US_RE.search(pm.group(1)):
            place = cand
    if re.search(r"\bremote(ly)?\b", t) and not place:
        place = "remote"
    practice = bool(re.search(r"practice|don'?t (actually )?(submit|send|apply)|do not (submit|send)|dry[- ]?run|"
                              r"without (submitting|sending)|test run|just fill", t))
    tonight = bool(re.search(r"tonight|at night|overnight|when i'?m (asleep|sleeping)", t))
    what = " ".join(x for x in ["remote" if place == "remote" else "", " / ".join(r for r, _ in roles),
                                "internships and co-ops"] if x)
    summary = (f"Search all your job sources for {what}" + (f" in {place.title()}" if place and place != "remote" else "")
               + (f", then tailor and apply to the best matches until {n} {'are' if n > 1 else 'is'} sent (one that can't be sent is "
                  "replaced by the next best)" if cfg.get("selection", {}).get("until_sent", True) and not practice
                  else f", then tailor a resume and apply to the best {n}")
               + (". Practice only: forms are filled, nothing is sent." if practice else ".")
               + (" Saved for tonight's run." if tonight else ""))
    return {"count": n, "roles": [r for r, _ in roles], "terms": [x for _, ts in roles for x in ts], "place": place,
            "practice": practice, "tonight": tonight, "text": text.strip()[:300], "summary": summary}


def until_sent(plan, cfg, mode, practice):
    """A request that keeps going until its count is sent ([selection] until_sent): not a practice run or Wait mode."""
    return bool(plan) and cfg.get("selection", {}).get("until_sent", True) and mode != "off" and not practice


class Finder:
    """A request's matches, best first. The best keyword matches are rated by Claude against your resume first (like
    your top list), and only those rated at least [list] min_fit are tailored: a keyword match can still be a poor fit,
    and each tailoring is a long Claude run. Without Claude, the keyword order is used. `more(k)` gives the next k, so a
    request can keep going when a pick turns out not to be sendable ([selection] until_sent)."""

    def __init__(self, plan, cfg, sendable_only=False):
        """sendable_only: leave out jobs only on a site that turns away automated browsers (Adzuna...): they always end
        in Needs you, so a request that must send N would tailor them for nothing. They're listed for you instead."""
        import copy
        import tailor
        self.n, self.cfg = plan["count"], cfg
        c = copy.deepcopy(cfg)
        c.setdefault("selection", {}).update(top_n=self.n, focus_terms=plan.get("terms") or [], focus_location=plan.get("place") or "")
        c["search"]["top_n_to_tailor"] = self.n
        pool, skipped = F.main(c, pool=True)  # every eligible match, best first; none marked seen yet
        self.skipped = [(j, search_reason(j, self.n)) for j in skipped]
        max_research, n_research, self.cands = int(c["selection"].get("max_research", 5)), 0, []
        for j in pool:
            done = tailored_before(tailor.folder_for(j))
            if done:
                self.skipped.append((j, done)); continue
            if sendable_only and F.human_check_site(j):
                site = re.search(r"adzuna|smartrecruiters|bamboohr", f"{j['url']} {j.get('apply_url') or ''}", re.I)
                self.skipped.append((j, f"human check: only on {site.group(0).title() if site else 'a site'}, which turns away "
                                        "automated browsers (apply yourself)")); continue
            if j["kind"] == "research" and n_research >= max_research:
                self.skipped.append((j, f"research limit ({max_research}) reached")); continue
            n_research += j["kind"] == "research"
            self.cands.append(j)
        self.batch, self.start, self.spare, self.rated, self.picked = max(3 * self.n, self.n + 5), 0, [], {}, []

    def more(self, k, limit=0):
        """Up to k more of the best matches, best first. A batch is rated at a time (one cheap Claude call); when too
        few fit, the next batch, up to `limit` candidates (30 + 3n by default)."""
        limit, got = limit or 30 + 3 * self.n, []
        while len(got) < k:
            if self.spare:
                got.append(self.spare.pop(0)); continue
            if self.start >= min(len(self.cands), limit):
                break
            chunk = self.cands[self.start:self.start + self.batch]
            self.start += self.batch
            good, rated = rated_best(chunk, len(chunk), self.cfg)
            self.rated.update(rated)
            self.spare = list(good) if rated else list(chunk)  # without Claude: the keyword order
        seen_path = F.DATA / "seen.json"  # what's tailored now isn't offered again; the rest compete next time
        seen = json.loads(seen_path.read_text()) if seen_path.exists() else {}
        for j in got:
            seen[j["id"]] = seen[F.same_job_key(j)] = F.NOW.isoformat()
        seen_path.write_text(json.dumps(seen))
        self.picked += got
        return got

    def left_out(self):
        """(job, reason) for every match that wasn't picked."""
        min_fit, ids, out = self.rated.get("_min", 0), {j["id"] for j in self.picked}, list(self.skipped)
        for j in self.cands:
            if j["id"] in ids:
                continue
            fit = self.rated.get(j["id"])
            out.append((j, f"rated {fit[0]:.0f}/10 for your resume by Claude, below {min_fit:.0f} ({fit[1]})" if fit and fit[0] < min_fit
                        else f"not in your top {self.n}"))
        return out


def search_for(plan, cfg):
    """Run the nightly search, narrowed to the request. Returns (picked, skipped as (job, reason))."""
    f = Finder(plan, cfg)
    return f.more(f.n), f.left_out()


def tailored_before(folder):
    """Why a job tailored on an earlier run wasn't sent (low ATS, low fit, not eligible, you skipped it), or ''."""
    f = Path(folder)
    if (f / "skipped.flag").exists() and not (f / "submitted.flag").exists():
        return "tailored before and not sent: " + (f / "skipped.flag").read_text().strip()[:80]
    try:
        if json.loads((f / "manifest.json").read_text()).get("eligibility") == "blocked":
            return "tailored before: not eligible"
    except Exception:
        pass
    return ""


def rated_best(cands, n, cfg):
    """(the best n of cands by Claude's fit rating, at least [list] min_fit; {id: (fit, why), "_min": min_fit})."""
    try:
        import assistant
        import shortlist
        st = shortlist.settings(cfg)
        if not st["rate_with_claude"] or not assistant.backend() or not cands:
            return cands[:n], {}
        progress.event("find", f"Rating your {len(cands)} best keyword matches against your resume (Claude)")
        detail = {}
        got = shortlist.rate([shortlist.describe(j) for j in cands], st, cfg, detail)
    except Exception as e:
        progress.event("find", f"Couldn't rate the matches ({type(e).__name__}): using the keyword order", level="warn")
        return cands[:n], {}
    if not got:
        return cands[:n], {}
    for j in cands:
        if j["id"] in got:
            j["claude_fit"], j["claude_why"] = got[j["id"]]
            j.update(detail.get(j["id"], {}))  # the score out of 100 and its parts
    last = cfg.get("selection", {}).get("human_check_sites_last", True)  # sites that block automated browsers: after the rest
    good = sorted((j for j in cands if got.get(j["id"], (0,))[0] >= st["min_fit"]),
                  key=lambda j: (last and F.human_check_site(j), -got[j["id"]][0]))
    progress.event("find", f"{len(good)} of {len(cands)} rated {st['min_fit']:.0f}/10 or better", level="ok" if good else "warn")
    return good[:n], {**got, "_min": st["min_fit"]}


def search_reason(j, n):
    """Why the search left a job out, in the same words as for your own links. For the search's own choices the
    reason is a fit score or the title, so its category says it."""
    cat, why = j.get("skip_category") or "", j.get("skip_reason") or ""
    if cat.startswith("Not in this run's top"):
        return f"not in your top {n} ({why})"
    if cat.startswith("Research limit"):
        return cat.lower()
    if cat == "Not a technical role":
        return "not a technical role"
    return why or cat.lower() or "skipped"


RESULT = ROOT / "data" / "import" / "last_result.json"   # shown on the dashboard under "Apply to jobs you found"

# why a job was left out, in plain words, and what you can do about it
EXPLAIN = [
    (r"^tailored before", "Tailored before, not sent", "An earlier run made a resume for it and didn't send it (low ATS or fit, not eligible, or you skipped it)."),
    (r"^human check: only on", "Only on a site that blocks automated browsers",
     "Adzuna and SmartRecruiters ask \"are you human?\", so Job Hunter can't send these by itself. Open the link and apply yourself."),
    # first: Claude's reason in brackets may mention sponsorship, government...
    (r"by claude, below", "Not a close enough match", "Claude rated it below your top list's minimum fit for your resume (Top list → Lowest fit)."),
    (r"^a title your search leaves out", "Title left out by your search",
     "Its title has a word your search skips (senior, manager, lead…). Change the list in config.toml (Search → exclude)."),
    (r"not an internship", "Not an internship or co-op",
     "Your search settings keep only intern / co-op titles (and no senior ones), like the nightly run."),
    (r"signed in", "Needs a login to apply",
     "LinkedIn, Wellfound, Y Combinator and similar sites need you signed in. Job Hunter never signs in for you: open these and apply yourself."),
    (r"defense contractor", "Defense contractor", "These nearly always need U.S. citizenship or a security clearance, so they're always skipped."),
    (r"government", "Government employer", "Government jobs need U.S. citizenship, so they're always skipped."),
    (r"citizen|u\.s\. person", "U.S. citizenship required", "The posting asks for U.S. citizenship or a U.S. person."),
    (r"clearance|screening", "Security clearance", "The posting asks for a clearance or government screening."),
    (r"cpt|sponsor", "No sponsorship, CPT/OPT not mentioned", "The posting says it doesn't sponsor and doesn't say it takes CPT/OPT students."),
    (r"account required", "Needs an account (Workday, Taleo…)", "These sites need an account per company; apply yourself if you want them."),
    (r"outside the u\.s", "Location not clearly in the U.S.",
     "Your strict U.S. setting skips listings like \"North America\" or plain \"Remote\". If you know it's U.S.-based, apply yourself."),
    (r"only for undergrad|only for phd", "Not open to your degree level",
     "The posting is only for undergraduates or only for PhD students (Eligibility → degree_level in config.toml)."),
    (r"before you're available", "Starts before you're available",
     "The posting starts before your available date, by its title or its start date (Applying → Available from)."),
    (r"already applied", "Already applied", "Never twice: you've applied to this job before."),
    (r"days ago", "Too old", "Posted before your day limit (Applying → Only jobs posted within)."),
    (r"research limit|not in your top|not in this run", "Not in your best matches", "Good jobs that just missed your best matches (or the research limit)."),
    (r"not the role you asked|^not in ", "Not what you asked for", "They didn't match the role or place in your request. They stay in your normal runs."),
    (r"^fit \d|not a technical role", "Not a technical role", "Your runs only apply to technical roles."),
]


PHRASE = {  # (one, several)
    "Not an internship or co-op": ("isn't an internship or co-op", "aren't internships or co-ops"),
    "Needs a login to apply": ("needs a login to apply", "need a login to apply"),
    "Defense contractor": ("is at a defense contractor", "are at defense contractors"),
    "Government employer": ("is a government job", "are government jobs"),
    "U.S. citizenship required": ("needs U.S. citizenship", "need U.S. citizenship"),
    "Security clearance": ("needs a clearance", "need a clearance"),
    "No sponsorship, CPT/OPT not mentioned": ("doesn't sponsor", "don't sponsor"),
    "Needs an account (Workday, Taleo…)": ("needs a company account", "need a company account"),
    "Location not clearly in the U.S.": ("isn't clearly in the U.S.", "aren't clearly in the U.S."),
    "Already applied": ("you've already applied to", "you've already applied to"),
    "Too old": ("is too old", "are too old"),
    "Not open to your degree level": ("isn't open to your degree level", "aren't open to your degree level"),
    "Starts before you're available": ("starts before you're available", "start before you're available"),
    "Not what you asked for": ("didn't match your request", "didn't match your request"),
    "Not a technical role": ("isn't a technical role", "aren't technical roles"),
    "Not in your best matches": ("just missed your best matches", "just missed your best matches"),
    "Not a close enough match": ("isn't a close enough match", "aren't close enough matches"),
    "Tailored before, not sent": ("was tailored before and not sent", "were tailored before and not sent")}


def phrase(label, n):
    one, many = PHRASE.get(label, (label.lower(), label.lower()))
    return f"{n} {one if n == 1 else many}"


def explain(why):
    for rx, label, advice in EXPLAIN:
        if re.search(rx, why, re.I):
            return label, advice
    return why.split(" (")[0].capitalize(), ""


def by_auto(folder):
    """Sent by Job Hunter with no help from you."""
    return (folder / "submitted_by.txt").exists() and (folder / "submitted_by.txt").read_text().strip() == "auto"


def outcome(folder):
    """What happened to one picked job, from its folder."""
    if not folder or not (folder / "manifest.json").exists():
        return "failed", "the resume couldn't be made (see claude_log.txt)"
    m = json.loads((folder / "manifest.json").read_text())
    rd = lambda n: (folder / n).read_text().strip() if (folder / n).exists() else ""
    if (folder / "submitted.flag").exists():
        return ("check", rd("verify.flag")) if (folder / "verify.flag").exists() else ("sent", "")
    if m.get("eligibility") == "blocked":
        return "blocked", m.get("eligibility_reason", "not eligible")
    if (folder / "code.flag").exists():
        return "code", "waiting for the code it emailed you: tap Finish"
    if (folder / "needs_you.flag").exists():
        return "needs", rd("needs_you.flag")
    if (folder / "skipped.flag").exists():
        return "skipped", rd("skipped.flag")
    if (folder / "dryrun.flag").exists():
        return "practice", "filled, not sent (practice)"
    return "ready", "resume ready, not sent yet"


# reasons that won't change: the job leaves Browse jobs and your top list (a page that didn't load is not one of them)
FOR_GOOD = {"Not open to your degree level", "U.S. citizenship required", "Security clearance",
            "No sponsorship, CPT/OPT not mentioned", "Government employer", "Defense contractor",
            "Needs an account (Workday, Taleo…)", "Location not clearly in the U.S.", "Too old",
            "Starts before you're available", "Not an internship or co-op"}


def format_for(job, chosen):
    """The format you chose for this job's link ({link: format}), matched by link or by its posting id (reading a
    posting can change its link), else ""."""
    if not chosen:
        return ""
    for u in (job.get("url"), job.get("apply_url")):
        if u in chosen:
            return chosen[u]
    pid = ledger.posting_id(job.get("url") or "") or ledger.posting_id(job.get("apply_url") or "")
    return next((f for u, f in chosen.items() if pid and ledger.posting_id(u) == pid), "")


def mark_pool(skipped, rows=()):
    """Jobs this run found ineligible leave the match feed and the top list (pool entry "blocked" = why)."""
    why = {j["url"]: w for j, w in skipped if explain(w)[0] in FOR_GOOD}
    why.update({r["url"]: r["why"] for r in rows if r.get("outcome") == "blocked"})
    if not why:
        return 0
    import shortlist
    pool, n = shortlist.load(), 0
    for e in pool.values():
        w = why.get(e.get("url")) or why.get(e.get("apply_url"))
        if w and not e.get("blocked"):
            e["blocked"], n = w, n + 1
    if n:
        shortlist.save(pool)
        shortlist.write_list(pool)
    return n


def write_result(source, total, picked, skipped, problems, folders, practice, goal=0):
    """The run's result in plain words for the dashboard (and the end-of-run alert). Returns the headline."""
    groups = {}
    for j, why in skipped:
        label, advice = explain(why)
        g = groups.setdefault(label, {"reason": label, "advice": advice, "jobs": []})
        g["jobs"].append({"title": j["title"], "company": j["company"], "url": j["url"], "detail": why})
    groups = sorted(groups.values(), key=lambda g: -len(g["jobs"]))
    for g in groups:
        g["count"], g["jobs"] = len(g["jobs"]), g["jobs"][:60]
    rows = [{"title": j["title"], "company": j["company"], "url": j["url"], "fit": j.get("fit_score"),
             "folder": folders[j["id"]].name if folders.get(j["id"]) else "",
             **dict(zip(("outcome", "why"), outcome(folders.get(j["id"]))))} for j in picked]
    head = headline(rows, total, groups, practice, goal)
    try:
        mark_pool(skipped, rows)
    except Exception as e:
        print(f"Couldn't update your matches: {e}")
    RESULT.parent.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps({"time": datetime.now().isoformat(timespec="seconds"), "source": source,
                                  "headline": head, "picked": rows, "groups": groups, "problems": problems,
                                  "practice": practice, "total": total, "goal": goal}, indent=1))
    return head


def headline(rows, total, groups, practice, goal=0):
    top = ", ".join(phrase(g["reason"], g["count"]) for g in groups[:4]).rstrip(".")
    if not rows:
        return (f"Nothing to apply to. Of {total} job{'s' if total != 1 else ''}, none passed your rules"
                + (f": {top}." if top else ".") if total else "No jobs could be read from what you gave it.")
    n = lambda k: sum(r["outcome"] == k for r in rows)
    sent = n("sent") + n("check")
    parts = [f"{sent} sent" if not practice or sent else "", f"{n('practice')} filled for practice" if practice and (n("practice") or not sent) else "",
             f"{n('code')} waiting for your code" if n("code") else "", f"{n('needs')} need you" if n("needs") else "",
             f"{n('skipped')} skipped" if n("skipped") else "", f"{n('blocked')} not eligible" if n("blocked") else "",
             f"{n('failed')} failed" if n("failed") else ""]
    done = sent + (n("practice") if practice else 0)
    short = (f" You asked for {goal}: no other match fit you and your rules this time"
             + (" (the ones waiting for you count once you send them)." if n("code") or n("needs") else ".")
             if goal and done < goal else "")
    return f"Your best {len(rows)} of {total}: " + ", ".join(x for x in parts if x) + "." + short


def current_result(r):
    """The Results card as things are now: each job's status from its folder (sent, waiting for a code...), not as it
    was when the run ended."""
    if not r or not any(x.get("folder") for x in r.get("picked", [])):
        return r
    for x in r["picked"]:
        if x.get("folder"):
            x["outcome"], x["why"] = outcome(APPS / x["folder"])
    if "total" in r:
        r["headline"] = headline(r["picked"], r["total"], r.get("groups", []), r.get("practice"), r.get("goal", 0))
    return r


def main(argv):
    watch, practice, nightly = "--watch" in argv, "--practice" in argv, "--nightly" in argv
    anyway = "--anyway" in argv and not nightly  # your own Apply tap: try it even if it breaks your usual rules
    args = [a for a in argv if a not in ("--watch", "--practice", "--nightly", "--anyway")]
    links, files = [], []
    plan = None
    chosen_formats = {}
    if "--request" in args:  # from the dashboard: {"links": [...], "files": [...]} or {"plan": {...}}
        req = json.loads(Path(args[args.index("--request") + 1]).read_text())
        links, files, plan = req.get("links", []), req.get("files", []), req.get("plan")
        chosen_formats = req.get("formats") or {}  # link -> resume format you chose in the job's details
    else:
        while args:
            a = args.pop(0)
            if a == "--file" and args:
                files.append(args.pop(0))
            elif URL_RE.match(a):
                links.append(a)
    links = [u for t in links for u in URL_RE.findall(t)]
    if not links and not files and not plan:
        print(__doc__)
        return
    cfg = tomllib.loads((ROOT / "config.toml").read_text())
    mode = cfg.get("auto_apply", {}).get("mode", "off") if nightly else "submit"
    practice = practice or mode == "dry-run"
    end = (lambda: None) if nightly else (lambda: progress.end_run("ok"))  # run.sh ends tonight's run itself
    progress.ensure_run("your jobs")
    progress.stage("find", "running")
    if plan:  # "search for an internship and apply to only 1"
        practice = practice or plan.get("practice", False)
        progress.event("run", f"Your request: \"{plan.get('text', '')}\" → {plan.get('summary', '')}")
        finder = Finder(plan, cfg, sendable_only=until_sent(plan, cfg, mode, practice))
        finder.more(finder.n)
        picked = finder.picked  # grows when a pick can't be sent and [selection] until_sent is on
        skipped = finder.left_out()
        jobs, problems, source, early = picked, [], "your request", []
    else:
        jobs, problems, from_sheet, early = gather(links, files, cfg)
        for j in jobs:
            if f := format_for(j, chosen_formats):
                j["format"] = f
        n_sheets = len(files) + sum(1 for l in links if SHEET_RE.search(l))
        n_links = sum(1 for l in links if not SHEET_RE.search(l))
        source = ", ".join(x for x in [f"{n_sheets} spreadsheet{'s' if n_sheets > 1 else ''}" if n_sheets else "",
                                       f"{n_links} link{'s' if n_links > 1 else ''}" if n_links else ""] if x)
        picked, skipped = prepare(jobs, cfg, rank=from_sheet or nightly, anyway=anyway)  # a list for tonight: best top_n
    for p in problems:
        progress.event("find", p, level="warn")
    skipped = early + skipped
    reasons = {}
    for j, why in skipped:
        reasons.setdefault(explain(why)[0], []).append(j)  # "Not a close enough match", not a cut-off "rated"
    if len(skipped) > 15:  # a big sheet: one line per reason, not one per job
        for why, js in sorted(reasons.items(), key=lambda kv: -len(kv[1])):
            progress.event("find", f"Skipped {len(js)}: {why}", level="warn")
    else:
        for j, why in skipped:
            progress.event("find", f"Skipped {j['title']} @ {j['company']}: {why}", level="warn")
    if picked:
        lst = ROOT / "data" / "import" / f"picked-{datetime.now():%Y%m%d-%H%M%S}.md"
        lst.parent.mkdir(parents=True, exist_ok=True)
        lst.write_text("# Your best matches\n\n" + "\n".join(
            f"{n}. {j['title']} @ {j['company']} ({j['location'] or 'location not listed'}), fit {j['fit_score']}  \n   {j['url']}"
            for n, j in enumerate(picked, 1)) + "\n")
        progress.event("find", "Your best matches: " + "; ".join(f"{n}. {j['title']} @ {j['company']}"
                                                              for n, j in enumerate(picked[:20], 1)), level="ok")
    summary = f"{len(picked)} of {len(jobs)} job(s) ready" + (f", {len(skipped)} skipped" if skipped else "")
    progress.stage("find", "done", summary)
    progress.event("find", summary, level="ok" if picked else "warn")
    print(summary)
    total = len(picked) + len(skipped) if plan else len(jobs) + len(early)
    sel = cfg.get("selection", {})
    goal = plan["count"] if until_sent(plan, cfg, mode, practice) else 0
    if not picked:
        head = write_result(source, total, picked, skipped, problems, {}, practice, goal)
        progress.event("run", head, level="warn")
        notify.send("Your jobs", head, path="/#resultPanel", priority=3)
        end()
        return

    import tailor
    import auto_apply
    by_job = {}

    def make(j):
        """The folder for one picked job: its earlier resume if there is one, else tailored now."""
        folder = tailor.folder_for(j)  # the same posting found by another link keeps its folder and resume
        by_job[j["id"]] = folder
        tailor.retire_long_resume(folder)  # a resume over one page is never reused: tailored again, at one page
        if (folder / "manifest.json").exists():  # already tailored: use that resume instead of tailoring again
            m = json.loads((folder / "manifest.json").read_text())
            import formats
            if (j.get("format") and formats.key(m.get("format")) != j["format"] and m.get("eligibility") != "blocked"
                    and not (folder / "submitted.flag").exists()):  # you chose another format: a new resume in it
                (folder / "manifest.json").rename(folder / f"manifest.{formats.key(m.get('format')) or 'old'}.json")
                for flag in ("attempts.txt", "skipped.flag"):
                    (folder / flag).unlink(missing_ok=True)
                return tailor.main(jobs=[j])
            if (j.get("anyway") and m.get("eligibility") == "blocked" and m.get("reason") != "the posting is closed"
                    and not (folder / "submitted.flag").exists()):
                jd = folder / "jd.txt"
                full = {**j, "description": jd.read_text(errors="replace") if jd.is_file() else j.get("description", "")}
                if not F.hard_stop(full, cfg):  # blocked for a rule your Apply tap skips: tailor it again, for you
                    (folder / "manifest.json").rename(folder / "manifest.blocked.json")
                    for flag in ("attempts.txt", "skipped.flag"):
                        (folder / flag).unlink(missing_ok=True)
                    return tailor.main(jobs=[j])
            return [folder] if m.get("eligibility") != "blocked" and not (folder / "submitted.flag").exists() else []
        return tailor.main(jobs=[j])

    auto_only = bool(goal) and sel.get("count_only_automatic", True)

    def sent_count():
        """Picked jobs sent so far (filled, for a practice run). One waiting for you counts once you send it, unless
        [selection] count_only_automatic: then only the ones sent with no help from you count toward the goal."""
        ok = ("sent", "check", "practice") if practice else ("sent", "check")
        return sum(outcome(f)[0] in ok and (not auto_only or by_auto(f))
                   for f in (by_job.get(j["id"]) for j in picked) if f)

    max_tailored = max(goal, int(sel.get("max_tailored", 40)))

    class OneByOne:
        """Jobs for auto_apply.run, tailored one at a time as it asks for the next (one browser for the whole run,
        so applications that need you stay open in their tabs while it carries on). With a goal ("apply to 10"), a
        pick that isn't sent (not eligible on its full posting, low ATS, closed...) is replaced by the next best match
        until the goal is sent, at most [selection] max_tailored picks."""
        lazy = True

        def __len__(self):
            return len(picked)

        def __iter__(self):
            n = 0
            while True:
                if n == len(picked):  # the earlier ones are done (sent, waiting for you, or not sendable)
                    short = goal - sent_count()
                    if short <= 0 or len(picked) >= max_tailored:
                        break
                    new = finder.more(min(short, max_tailored - len(picked)), limit=len(finder.cands))
                    if not new:
                        progress.event("find", f"{goal - short} of {goal} sent: no more matches that fit you", level="warn")
                        break
                    progress.event("find", f"{goal - short} of {goal} sent so far, so {len(new)} more of your best matches: "
                                   + "; ".join(f"{j['title']} @ {j['company']}" for j in new), level="ok")
                j = picked[n]
                n += 1
                progress.event("run", f"Job {n}: {j['title']} @ {j['company']}"
                               + (f" ({sent_count()} of {goal} sent so far)" if goal else f" of {len(picked)}"))
                yield from make(j)

    if mode == "off":
        for j in picked:
            if make(j):
                progress.event("apply", f"{j['title']} @ {j['company']}: resume ready (apply mode is Wait, nothing sent)")
    else:
        # counting only automatic sends: one that needs you is left open in its tab and it moves on (no waiting)
        runner = OneByOne()
        runner.anyway = anyway  # auto_apply: your own tap skips the rules it skipped here
        auto_apply.run(only=runner, watch=watch and not auto_only, practice=practice)
    if plan:  # the picks added on the way aren't "not in your top N" any more
        skipped = finder.left_out()
        total = len(picked) + len(skipped)
    head = write_result(source, total, picked, skipped, problems, by_job, practice, goal)
    progress.event("run", head, level="ok")
    notify.send("Your jobs", head, path="/#resultPanel", priority=3)
    end()


if __name__ == "__main__":
    main(sys.argv[1:])
