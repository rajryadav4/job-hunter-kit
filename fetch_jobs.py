#!/usr/bin/env python3
"""
Fetch the latest jobs from GitHub internship lists + 16 job sites/APIs (company application systems found in those
lists are searched too),
filter them against config.toml, drop ones already reported, and write a report.

Outputs:
  reports/jobs_YYYY-MM-DD_HHMM.md   human-readable report
  data/latest_jobs.json             new matches, best first (used by tailor.py)
  data/latest_report.txt            path of the newest report
  data/seen.json                    jobs already reported, so you never see repeats
"""
from __future__ import annotations

import hashlib
import html
import threading
from concurrent.futures import ThreadPoolExecutor
import json
import os
import re
import ssl
import tomllib
import urllib.parse
import urllib.request

import ledger
import progress
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA, REPORTS = ROOT / "data", ROOT / "reports"
UA = "Mozilla/5.0 (compatible; personal-job-search-script)"
NOW = datetime.now(timezone.utc)
ERRORS: list[str] = []


def load_dotenv(path=ROOT / ".env"):
    """Read KEY=VALUE lines from .env  without overriding real env vars."""
    import os
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip().removeprefix("export ").strip(), v.strip().strip('"').strip("'"))


load_dotenv()

# Use certifi's trusted certificates when available (fixes CERTIFICATE_VERIFY_FAILED on macOS Python).
try:
    import certifi
    SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    SSL_CTX = ssl.create_default_context()


# ---------------------------------------------------------------- helpers
def get_json(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30, context=SSL_CTX) as r:
        return json.loads(r.read().decode("utf-8", errors="replace"))


def to_dt(v):
    """Parse epoch seconds/ms, ISO-8601 or RFC-2822 dates. Returns aware datetime or None."""
    if v in (None, ""):
        return None
    try:
        if isinstance(v, (int, float)) or str(v).isdigit():
            v = float(v)
            return datetime.fromtimestamp(v / 1000 if v > 1e12 else v, tz=timezone.utc)
        s = re.sub(r"\s*UTC$", "+00:00", str(v).strip().replace("Z", "+00:00"))  # Recruitee: "2026-10-15 09:31:36 UTC"
        try:
            dt = datetime.fromisoformat(s)
        except ValueError:
            dt = parsedate_to_datetime(s)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def strip_html(s: str) -> str:
    """Posting HTML -> plain text that keeps its shape: paragraphs and headings on their own lines, list items as
    "• " bullets, at most one blank line in a row (the job details panel shows it like the posting)."""
    s = re.sub(r"<li[^>]*>", "\n• ", s or "", flags=re.I)
    s = re.sub(r"<h[1-6][^>]*>", "\n\n", s, flags=re.I)
    s = re.sub(r"</li>", "", s, flags=re.I)
    s = re.sub(r"<br\s*/?>|</p>|<p(\s[^>]*)?>|</h[1-6]>|</div>|</ul>|</ol>", "\n", s, flags=re.I)
    s = html.unescape(re.sub(r"<[^>]+>", "", s))
    s = re.sub(r"[ \t\xa0]+\n", "\n", s)
    return re.sub(r"\n{3,}", "\n\n", s).strip()


def job(source, company, title, location, url, posted=None, description="", apply_url=None, sponsorship=""):
    return {
        "sponsorship": sponsorship or "",
        "source": source,
        "company": (company or "").strip(),
        "title": (title or "").strip(),
        "location": (location or "").strip() if isinstance(location, str) else ", ".join(location or []),
        "url": url or "",
        "apply_url": apply_url or url or "",
        "posted": posted.isoformat() if posted else None,
        "description": strip_html(description)[:15000],
    }


WORKERS = 10  # company boards and pages read at the same time (each is a small public API call)


def run_each(fn, items, workers=WORKERS):
    """[(item, result, error)] for fn over items, `workers` at a time, in the items' order. An item that fails
    doesn't stop the others."""
    items = list(items or [])

    def one(it):
        try:
            return it, fn(it), None
        except Exception as e:
            return it, None, e
    if workers <= 1 or len(items) <= 1:
        return [one(it) for it in items]
    with ThreadPoolExecutor(max_workers=min(workers, len(items))) as pool:
        return list(pool.map(one, items))


def per_item(label, items, fn, workers=WORKERS):
    """Run fn on each item; one failing company/keyword doesn't stop the rest."""
    out = []
    for it, got, err in run_each(fn, items, workers):
        if err is None:
            out.extend(got)
        else:
            name = it if isinstance(it, str) else it.get("name", it)
            ERRORS.append(f"{label} [{name}]: {err}")
    return out


# ---------------------------------------------------------------- board discovery
# Links to a company's application system found in any source (GitHub lists, Adzuna...) reveal its job board.
# Those boards are saved in data/boards.json and checked for ALL their internships. Every system here has a
# public list of openings and an application form that needs no account.
BOARD_PATTERNS = {
    "greenhouse": re.compile(r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?:embed/job_app\?(?:[^#]*&)?for=)?([a-z0-9_-]+)", re.I),
    "lever": re.compile(r"jobs\.(?:eu\.)?lever\.co/([a-z0-9_.-]+)", re.I),
    "ashby": re.compile(r"jobs\.ashbyhq\.com/([a-z0-9_.%-]+)", re.I),
    "smartrecruiters": re.compile(r"(?:jobs|careers)\.smartrecruiters\.com/([a-z0-9_-]+)", re.I),
    "workable": re.compile(r"apply\.workable\.com/([a-z0-9_-]+)", re.I),
    "rippling": re.compile(r"ats\.rippling\.com/([a-z0-9_-]+)", re.I),
    "bamboohr": re.compile(r"([a-z0-9-]+)\.bamboohr\.com", re.I),
    "breezy": re.compile(r"([a-z0-9-]+)\.breezy\.hr", re.I),
    "recruitee": re.compile(r"([a-z0-9-]+)\.recruitee\.com", re.I),
}
BOARD_SKIP = {"embed", "jobs", "job_app", "v1", "api", "apply", "careers", "search", "oneclick-ui", "j", "www", "app"}
BOARDS: dict = {}       # filled in main()
_LOCAL = threading.local()
DISCOVERY: dict = {}    # [discovery] config


def load_boards():
    p = DATA / "boards.json"
    b = json.loads(p.read_text()) if p.exists() else {}
    for ats in BOARD_PATTERNS:
        b.setdefault(ats, {})
    return b


def discover_boards(jobs):
    if not DISCOVERY.get("enabled", True):
        return
    for j in jobs:
        for url in {j.get("url", ""), j.get("apply_url", "")}:
            for ats, pat in BOARD_PATTERNS.items():
                m = pat.search(url or "")
                if m:
                    tok = urllib.parse.unquote(m.group(1)).lower().strip(".")
                    if tok and tok not in BOARD_SKIP and tok not in BOARDS[ats]:
                        BOARDS[ats][tok] = {"first_seen": NOW.isoformat(), "last_checked": "", "fails": 0}


def pick_boards(ats, configured):
    """Configured companies every run, plus the discovered boards checked longest ago (round-robin)."""
    configured = [c.lower() for c in (configured or [])]
    if not DISCOVERY.get("enabled", True) or getattr(_LOCAL, "one_board", False):
        return configured
    pool = [(v.get("last_checked", ""), t) for t, v in BOARDS.get(ats, {}).items()
            if t not in configured and v.get("fails", 0) < 2]
    picked = [t for _, t in sorted(pool)[: int(DISCOVERY.get("max_boards_per_run", 60))]]
    for t in picked:
        BOARDS[ats][t]["last_checked"] = NOW.isoformat()
    return configured + picked


def board_items(label, ats, tokens, fn):
    """Like per_item, but a discovered board that fails twice is dropped quietly."""
    out, quiet = [], 0
    for t, got, e in run_each(fn, tokens):
        if e is None:
            out.extend(got)
            if t in BOARDS.get(ats, {}):
                BOARDS[ats][t]["fails"] = 0
        else:
            if t in BOARDS.get(ats, {}) and BOARDS[ats][t].get("first_seen"):
                BOARDS[ats][t]["fails"] = BOARDS[ats][t].get("fails", 0) + 1
                quiet += 1
            else:
                ERRORS.append(f"{label} [{t}]: {e}")
    if quiet:
        ERRORS.append(f"{label}: {quiet} discovered board(s) unreachable (dropped after 2 failures)")
    return out


# Browse everything ([browse] collect_all): the search keeps every early-career role in every field and place, and
# Browse jobs filters it. Company boards still read only early-career titles (reading every senior posting's text at
# hundreds of companies would take hours); the GitHub lists are early-career already, so only senior titles leave.
COLLECT = {"all": False, "max_age_days": 30}
EARLY_RE = re.compile(r"\b(intern|interns|internship|co-?op|new[- ]?grads?|new graduates?|graduate|entry[- ]level|junior|jr\.?|"
                      r"associate|apprentice(ship)?|university|campus|early[- ]career|residency|fellowship|student|"
                      r"(engineer|developer|analyst|scientist)\s*(i|1)\b)", re.I)
SENIOR_RE = re.compile(r"\b(senior|sr\.?|staff|principal|lead|director|manager|head of|vice president|vp|chief|"
                       r"architect|distinguished)\b", re.I)


def title_ok(title, s):
    if COLLECT["all"]:  # every early-career title, whatever the field; Browse jobs filters the rest
        return bool(EARLY_RE.search(title or "")) and not SENIOR_RE.search(title or "")
    return not title_reason(title, s)


def title_reason(title, s):
    """Why a title is left out by your search, in the words the Results card explains, else ''."""
    t = (title or "").lower()
    early = too_early(title, s)
    if early:
        return f"starts {early}, before you're available (by its title)"
    req = s.get("title_must_include", [])
    if req and not any(re.search(rf"\b{re.escape(w.lower())}(s|ship|ships)?\b", t) for w in req):
        return "not an internship / co-op"
    word = next((x for x in s.get("exclude", []) if x.lower() in t), "")
    if word:
        term = TERM_TOKEN_RE.search(word)
        return (f"starts {word.title()}, before you're available (by its title)" if term else
                f"a title your search leaves out (\"{word}\": Search → exclude)")
    return ""


# A term in a title: "Summer 2027", "2027 Winter Term", "Spring & Summer 2027", "(Jan - Apr 2027)"
SEASON_MONTH = {"spring": 1, "winter": 1, "summer": 5, "fall": 9, "autumn": 9}
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
TERM_TOKEN_RE = re.compile(r"\b(spring|summer|fall|autumn|winter|jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|"
                           r"june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b|"
                           r"\b(20\d\d)\b", re.I)


def title_terms(title):
    """[(year, month, "Winter 2027")] for each term the title names. A season or month takes the year that follows it
    ("Spring & Summer 2027", "Jan - Apr 2027"), else the year right before it ("2027 Winter Term")."""
    toks = [(m.group(1) or "").lower() or int(m.group(2)) for m in TERM_TOKEN_RE.finditer(title or "")]
    out = []
    for i, t in enumerate(toks):
        if isinstance(t, int):
            continue
        year = next((y for y in toks[i + 1:] if isinstance(y, int)), None)
        if year is None and i and isinstance(toks[i - 1], int):
            year = toks[i - 1]
        if year:
            month = SEASON_MONTH.get(t) or MONTHS.index(t[:3]) + 1
            out.append((year, month, f"{t.title()} {year}"))
    return out


# where a description states when the internship starts: "Start Date: January 2027", "running from January 2027
# through June 2027", "Winter / Spring Co-Op: January 11, 2027 - April 30, 2027", "Starting Date: Fall 2026/Summer 2027"
START_AT_RE = re.compile(r"\b(?:start(?:ing)? dates?|starts? (?:in|on)|running from|program dates?|internship dates?|"
                         r"co-?op (?:dates?|period|term)|(?:winter|spring|summer|fall)(?: ?/ ?(?:winter|spring|summer|fall))? co-?op)"
                         r"\s*(?:is|are|will be)?\s*[:\-–]?\s*(.{0,60})", re.I)


def description_start(desc, s):
    """The start a description names when every start it names is before [search] available_from ("Start Date:
    January 2027"), else ''. Only a date right after "start date", "running from"... counts: other dates ("founded in
    2015", "graduating in 2027") don't."""
    starts = []
    for m in START_AT_RE.finditer(desc or ""):
        chunk = m.group(1)
        terms = title_terms(chunk)
        if not terms or not TERM_TOKEN_RE.match(chunk.lstrip(" :–-")):  # the date comes right after the words
            continue
        # a range ("January 2027 through June 2027") starts at its first date; a list of choices ("Fall 2026/Spring
        # 2027/Summer 2027 (flexible)") can start at any of them
        ranged = re.search(r"\b(through|thru|to|until)\b|\d\s*[–—-]\s*[a-z]", chunk, re.I)
        starts.append(terms[:1] if ranged else terms)
    if not starts:
        return ""
    flat = [t for ts in starts for t in ts]
    return too_early(" ".join(t[2] for t in flat), s)


def too_early(title, s):
    """The term a title names when every term in it starts before [search] available_from, else ''."""
    try:
        avail = datetime.strptime(str(s.get("available_from") or ""), "%Y-%m-%d")
    except ValueError:
        return ""
    terms = title_terms(title)
    if terms and all((y, m) < (avail.year, avail.month) for y, m, _ in terms):
        return terms[0][2]
    return ""


# ---------------------------------------------------------------- sources
def src_github(c, s):
    def one(repo):
        name = repo["name"]
        branches = [repo.get("branch", "dev")] + [b for b in ("dev", "main", "master") if b != repo.get("branch", "dev")]
        data, last = None, None
        for branch in branches:  # lists differ in which branch holds listings.json
            try:
                data = get_json(f"https://raw.githubusercontent.com/{name}/{branch}/.github/scripts/listings.json")
                break
            except Exception as e:
                last = e
        if data is None:
            raise last
        bad_terms = [t.lower() for t in repo.get("exclude_terms", [])]
        out = []
        for j in data:
            if j.get("active") is False or j.get("is_visible") is False:
                continue
            terms = [str(t).lower() for t in (j.get("terms") or [])]
            if terms and bad_terms and all(t in bad_terms for t in terms) and not COLLECT["all"]:
                continue  # with [browse] collect_all every open listing stays; Browse jobs' Season filter picks
            title = j.get("title") or ""
            if j.get("terms"):
                title += f" ({', '.join(j['terms'])})"
            out.append({**job(f"GitHub {name.split('/')[0]}", j.get("company_name"), title,
                              j.get("locations") or [], j.get("url"), to_dt(j.get("date_posted")),
                              sponsorship=str(j.get("sponsorship") or "")), "terms": [str(t) for t in j.get("terms") or []]})
        return out
    return per_item("GitHub", (c or {}).get("repos", []), one)


def src_greenhouse(tokens, s):
    """Greenhouse boards: list every job, then fetch the full description only for internship titles.
    Applications open on Greenhouse's own hosted form, which apply.py fills most reliably."""
    def one(t):
        d = get_json(f"https://boards-api.greenhouse.io/v1/boards/{t}/jobs")
        out = []
        for j in d.get("jobs", []):
            title = j.get("title") or ""
            if not title_ok(title, s):
                continue
            jid, desc = j.get("id"), ""
            try:
                det = get_json(f"https://boards-api.greenhouse.io/v1/boards/{t}/jobs/{jid}")
                desc = html.unescape(det.get("content") or "")
            except Exception:
                pass
            out.append(job("Greenhouse", j.get("company_name") or t, title,
                           (j.get("location") or {}).get("name"), j.get("absolute_url"),
                           to_dt(j.get("first_published") or j.get("updated_at")), desc,
                           apply_url=f"https://job-boards.greenhouse.io/{t}/jobs/{jid}"))
        return out
    return board_items("Greenhouse", "greenhouse", pick_boards("greenhouse", tokens), one)


def src_lever(companies, s):
    def one(c):
        d = get_json(f"https://api.lever.co/v0/postings/{c}?mode=json")
        return [job("Lever", c, j.get("text"), (j.get("categories") or {}).get("location"),
                    j.get("hostedUrl"), to_dt(j.get("createdAt")), j.get("descriptionPlain", ""),
                    j.get("applyUrl"))
                for j in d if title_ok(j.get("text"), s)]
    return board_items("Lever", "lever", pick_boards("lever", companies), one)


ASHBY_LIST = {"enabled": False}  # [sources.ashby_list]: the checked list of U.S. companies hiring on Ashby (ashby_list.py)


def src_ashby(orgs, s):
    """Ashby's public job board API, one request per company with every live job, its places and its pay range.
    Reads the companies in [sources] ashby, every company on the Ashby list (ashby_companies.json) when it's on,
    and the discovered boards checked longest ago."""
    names = {}
    if ASHBY_LIST.get("enabled") and not getattr(_LOCAL, "one_board", False):
        import ashby_list
        listed = ashby_list.load().get("companies", [])
        names = {c["slug"]: c.get("name") or c["slug"] for c in listed}
        orgs = list(dict.fromkeys([o.lower() for o in (orgs or [])] + list(names)))

    def one(o):
        d = get_json(f"https://api.ashbyhq.com/posting-api/job-board/{urllib.parse.quote(o)}?includeCompensation=true")
        out = []
        for j in d.get("jobs", []):
            if j.get("isListed") is False or not title_ok(j.get("title"), s):
                continue
            places = [j.get("location") or ""] + [x.get("location") or "" for x in j.get("secondaryLocations") or []]
            if j.get("isRemote") and not any("remote" in p.lower() for p in places):
                places.append("Remote")
            pay = (j.get("compensation") or {}).get("compensationTierSummary") or ""
            desc = j.get("descriptionPlain", "") + (f"\n\nCompensation: {pay}" if pay else "")
            out.append(job("Ashby", names.get(o, o), j.get("title"), "; ".join(dict.fromkeys(p for p in places if p)),
                           j.get("jobUrl"), to_dt(j.get("publishedAt")), desc, j.get("applyUrl")))
        return out
    return board_items("Ashby", "ashby", pick_boards("ashby", orgs), one)


def src_smartrecruiters(companies, s):
    def one(c):
        out, ids = [], set()
        for q in ("intern", "co-op"):
            d = get_json(f"https://api.smartrecruiters.com/v1/companies/{c}/postings?limit=100&country=us&q={q}")
            for p in d.get("content", []):
                if p.get("id") in ids or not title_ok(p.get("name"), s):
                    continue
                ids.add(p.get("id"))
                url, desc = f"https://jobs.smartrecruiters.com/{c}/{p.get('id')}", ""
                try:
                    det = get_json(p["ref"])
                    secs = (det.get("jobAd") or {}).get("sections") or {}
                    desc = "\n".join((secs.get(k) or {}).get("text", "") for k in ("jobDescription", "qualifications",
                                                                                    "additionalInformation"))
                    url = det.get("postingUrl") or url
                except Exception:
                    pass
                loc = p.get("location") or {}
                out.append(job("SmartRecruiters", (p.get("company") or {}).get("name") or c, p.get("name"),
                               loc.get("fullLocation") or ", ".join(x for x in (loc.get("city"), loc.get("region"), "USA") if x),
                               url, to_dt(p.get("releasedDate")), desc))
        return out
    return board_items("SmartRecruiters", "smartrecruiters", pick_boards("smartrecruiters", companies), one)


def src_workable(accounts, s):
    def one(a):
        d = get_json(f"https://apply.workable.com/api/v1/widget/accounts/{a}?details=true")
        return [job("Workable", d.get("name") or a, j.get("title"),
                    ", ".join(x for x in (j.get("city"), j.get("state"), j.get("country")) if x)
                    or ("Remote" if j.get("telecommuting") else ""),
                    j.get("url") or j.get("shortlink"), to_dt(j.get("published_on") or j.get("created_at")),
                    j.get("description", ""), j.get("application_url"))
                for j in d.get("jobs", []) if title_ok(j.get("title"), s)]
    return board_items("Workable", "workable", pick_boards("workable", accounts), one)


def src_rippling(boards, s):
    def one(b):
        out = []
        for j in get_json(f"https://api.rippling.com/platform/api/ats/v1/board/{b}/jobs"):
            if not title_ok(j.get("name"), s):
                continue
            det = {}
            try:
                det = get_json(f"https://api.rippling.com/platform/api/ats/v1/board/{b}/jobs/{j['uuid']}")
            except Exception:
                pass
            d = det.get("description") or ""
            out.append(job("Rippling", det.get("companyName") or b, j.get("name"),
                           (j.get("workLocation") or {}).get("label") or ", ".join(det.get("workLocations") or []),
                           j.get("url"), to_dt(det.get("createdOn")), "\n".join(d.values()) if isinstance(d, dict) else d))
        return out
    return board_items("Rippling", "rippling", pick_boards("rippling", boards), one)


def src_bamboohr(companies, s):
    def one(c):
        out = []
        for j in get_json(f"https://{c}.bamboohr.com/careers/list").get("result", []):
            if not title_ok(j.get("jobOpeningName"), s):
                continue
            det = {}
            try:
                det = get_json(f"https://{c}.bamboohr.com/careers/{j['id']}/detail").get("result", {}).get("jobOpening", {})
            except Exception:
                pass
            loc = det.get("location") or j.get("location") or {}
            out.append(job("BambooHR", c, j.get("jobOpeningName"),
                           ", ".join(x for x in (loc.get("city"), loc.get("state"), loc.get("country")) if x)
                           or ("Remote" if j.get("isRemote") else ""),
                           det.get("jobOpeningShareUrl") or f"https://{c}.bamboohr.com/careers/{j['id']}",
                           to_dt(det.get("datePosted")), det.get("description", "")))
        return out
    return board_items("BambooHR", "bamboohr", pick_boards("bamboohr", companies), one)


def src_breezy(companies, s):
    def one(c):
        out = []
        for j in get_json(f"https://{c}.breezy.hr/json"):
            if not title_ok(j.get("name"), s):
                continue
            loc = j.get("location") or {}
            out.append(job("Breezy", (j.get("company") or {}).get("name") or c, j.get("name"),
                           ", ".join(x for x in (loc.get("name"), (loc.get("country") or {}).get("name")) if x),
                           j.get("url"), to_dt(j.get("published_date"))))
        return out
    return board_items("Breezy", "breezy", pick_boards("breezy", companies), one)


def src_recruitee(companies, s):
    def one(c):
        d = get_json(f"https://{c}.recruitee.com/api/offers/")
        return [job("Recruitee", j.get("company_name") or c, j.get("title"),
                    j.get("location") or ", ".join(x for x in (j.get("city"), j.get("state_name"), j.get("country")) if x),
                    j.get("careers_url"), to_dt(j.get("published_at") or j.get("created_at")),
                    f"{j.get('description', '')}\n{j.get('requirements', '')}", j.get("careers_apply_url"))
                for j in d.get("offers", []) if title_ok(j.get("title"), s)]
    return board_items("Recruitee", "recruitee", pick_boards("recruitee", companies), one)


def src_remoteok(on, s):
    if not on:
        return []
    d = get_json("https://remoteok.com/api")
    return [job("RemoteOK", j.get("company"), j.get("position"), j.get("location") or "Remote",
                j.get("url"), to_dt(j.get("date") or j.get("epoch")), j.get("description", ""),
                j.get("apply_url"))
            for j in d if isinstance(j, dict) and j.get("position")]


def src_remotive(on, s):
    if not on:
        return []
    d = get_json("https://remotive.com/api/remote-jobs?limit=300")
    return [job("Remotive", j.get("company_name"), j.get("title"),
                j.get("candidate_required_location") or "Remote", j.get("url"),
                to_dt(j.get("publication_date")), j.get("description", ""))
            for j in d.get("jobs", [])]


def src_arbeitnow(on, s):
    if not on:
        return []
    d = get_json("https://www.arbeitnow.com/api/job-board-api")
    return [job("Arbeitnow", j.get("company_name"), j.get("title"),
                j.get("location") or ("Remote" if j.get("remote") else ""), j.get("url"),
                to_dt(j.get("created_at")), j.get("description", ""))
            for j in d.get("data", [])]


def src_jobicy(on, s):
    if not on:
        return []
    d = get_json("https://jobicy.com/api/v2/remote-jobs?count=50")
    return [job("Jobicy", j.get("companyName"), j.get("jobTitle"), j.get("jobGeo") or "Remote",
                j.get("url"), to_dt(j.get("pubDate")),
                j.get("jobDescription") or j.get("jobExcerpt", ""))
            for j in d.get("jobs", [])]


def src_himalayas(on, s):
    if not on:
        return []
    d = get_json("https://himalayas.app/jobs/api?limit=100")
    return [job("Himalayas", j.get("companyName"), j.get("title"),
                j.get("locationRestrictions") or ["Remote"],
                j.get("applicationLink") or j.get("guid"), to_dt(j.get("pubDate")),
                j.get("description") or j.get("excerpt", ""))
            for j in d.get("jobs", [])]


def src_themuse(categories, s):
    def one(cat):
        q = urllib.parse.urlencode({"page": 0, "category": cat})
        d = get_json(f"https://www.themuse.com/api/public/jobs?{q}")
        return [job("The Muse", (j.get("company") or {}).get("name"), j.get("name"),
                    [l.get("name", "") for l in j.get("locations", [])],
                    (j.get("refs") or {}).get("landing_page"), to_dt(j.get("publication_date")),
                    j.get("contents", ""))
                for j in d.get("results", [])]
    return per_item("The Muse", categories, one)


def src_hn(on, s):
    """Top-level comments in the latest 'Ask HN: Who is hiring?' thread."""
    if not on:
        return []
    stories = get_json("https://hn.algolia.com/api/v1/search_by_date"
                       "?tags=story,author_whoishiring&hitsPerPage=10")["hits"]
    story = next((h for h in stories if "who is hiring" in (h.get("title") or "").lower()), None)
    if not story:
        return []
    sid = story["objectID"]
    hits = get_json(f"https://hn.algolia.com/api/v1/search_by_date"
                    f"?tags=comment,story_{sid}&hitsPerPage=1000")["hits"]
    out = []
    for h in hits:
        if str(h.get("parent_id")) != str(sid):
            continue
        text = strip_html(h.get("comment_text", ""))
        first = text.splitlines()[0] if text else ""
        parts = [p.strip() for p in first.split("|")]
        out.append(job("HN Who's Hiring", parts[0][:80],
                       parts[1][:120] if len(parts) > 1 else first[:120],
                       " | ".join(parts[2:4]),
                       f"https://news.ycombinator.com/item?id={h['objectID']}",
                       to_dt(h.get("created_at")), text))
    return out


def adzuna_place(loc):
    """"SoMa, San Francisco, California, US" from Adzuna's area list. Adzuna says only "US" when it doesn't know
    where a job is (Apple's London internship came through like that): that counts as no location."""
    area = [a for a in loc.get("area") or [] if a]
    if len(area) <= 1:
        return ""
    return ", ".join(dict.fromkeys([*(loc.get("display_name") or "").split(", "), *reversed(area[1:]), area[0]])).strip(", ")


def src_adzuna(c, s):
    """Adzuna aggregates postings from many U.S. job sites. The usual approach:
    several searches x pages, exponential backoff on 429/5xx. Keys come from the ADZUNA_APP_ID /
    ADZUNA_APP_KEY environment variables (same names as that project) or from config.toml."""
    import os, time, urllib.error
    c = c or {}
    app_id = os.environ.get("ADZUNA_APP_ID") or c.get("app_id")
    app_key = os.environ.get("ADZUNA_APP_KEY") or c.get("app_key")
    if not c.get("enabled") or not app_id or not app_key:
        if c.get("enabled"):
            ERRORS.append("Adzuna: enabled but no app_id/app_key (set ADZUNA_APP_ID / ADZUNA_APP_KEY)")
        return []
    country = os.environ.get("ADZUNA_COUNTRY") or c.get("country", "us")

    def page(term, n):
        params = {"app_id": app_id, "app_key": app_key, "results_per_page": int(c.get("results_per_page", 50)),
                  "what": term, "max_days_old": int(c.get("max_days_old", 3)), "sort_by": "date",
                  "content-type": "application/json"}
        if c.get("title_only", True):
            params["title_only"] = term
        if c.get("where"):
            params["where"] = c["where"]
        url = f"https://api.adzuna.com/v1/api/jobs/{country}/search/{n}?" + urllib.parse.urlencode(params)
        for wait in (2, 4, 8, None):
            try:
                return get_json(url)
            except urllib.error.HTTPError as e:
                if e.code not in (429, 500, 502, 503, 504) or wait is None:
                    raise
            except OSError:
                if wait is None:
                    raise
            time.sleep(wait)

    def one(term):
        out = []
        for n in range(1, int(c.get("pages_per_search", 2)) + 1):
            d = page(term, n) or {}
            res = d.get("results", [])
            out += [job("Adzuna", (j.get("company") or {}).get("display_name"), j.get("title"),
                        adzuna_place(j.get("location") or {}), j.get("redirect_url"),
                        to_dt(j.get("created")), j.get("description", "")) for j in res]
            if len(res) < int(c.get("results_per_page", 50)):
                break  # last page
            time.sleep(1)
        return out
    return per_item("Adzuna", c.get("searches") or s.get("keywords", []), one, workers=1)  # its free key is rate-limited


# ---------------------------------------------------------------- the company's own link for job-board listings
# Job boards (Adzuna, The Muse...) link to their own page; the application itself is on the company's system. Adzuna's
# pages refuse automated browsers (a human check), so its listings are found again on the company's own board instead.
JOB_BOARDS = ("RemoteOK", "Remotive", "Arbeitnow", "Jobicy", "Himalayas", "The Muse", "HN Who's Hiring", "Adzuna")
DIRECT_RE = re.compile("|".join(p.pattern for p in BOARD_PATTERNS.values()) +
                       r"|jobvite\.com|recruitee\.com|teamtailor\.com|pinpointhq\.com|jazzhr\.com|applytojob\.com", re.I)
COMPANY_SUFFIX_RE = re.compile(r"\b(inc|incorporated|llc|corp|corporation|co|company|ltd|limited|plc|gmbh|group|holdings|the)\b\.?")
TITLE_NOISE = set("intern interns internship co op coop summer fall spring winter the and of for a to in at with "
                  "2025 2026 2027 2028 usa us remote hybrid".split())
_BOARD_JOBS: dict = {}
_GUESSED: dict = {}   # company key -> [(ats, token)] found by trying its name


def guess_boards(company):
    """A company's Greenhouse / Lever / Ashby board, found by trying its name ("Scale AI" -> scaleai, scale-ai) on their
    public job-board APIs. Boards found are remembered (data/boards.json), so the daily search covers them too."""
    key = company_key(company)
    if len(key) < 3:
        return []
    if key not in _GUESSED:
        found = []
        for tok in dict.fromkeys([key, re.sub(r"[^a-z0-9]+", "-", COMPANY_SUFFIX_RE.sub(" ", company.lower())).strip("-")]):
            for ats, url in (("greenhouse", f"https://boards-api.greenhouse.io/v1/boards/{tok}/jobs"),
                             ("lever", f"https://api.lever.co/v0/postings/{tok}?mode=json&limit=1"),
                             ("ashby", f"https://api.ashbyhq.com/posting-api/job-board/{tok}")):
                try:
                    d = get_json(url)
                except Exception:
                    continue
                if (isinstance(d, dict) and d.get("jobs") is not None) or (isinstance(d, list) and d):
                    found.append((ats, tok))
                    if DISCOVERY.get("enabled", True):
                        BOARDS.setdefault(ats, {}).setdefault(tok, {"first_seen": NOW.isoformat(), "last_checked": "", "fails": 0})
        _GUESSED[key] = found
    return _GUESSED[key]


def company_key(name):
    return re.sub(r"[^a-z0-9]", "", COMPANY_SUFFIX_RE.sub(" ", (name or "").lower()))


def _title_words(t):
    return {w for w in re.findall(r"[a-z0-9+#]+", re.sub(r"\([^)]*\)", " ", (t or "").lower())) if w not in TITLE_NOISE}


def same_title(a, b):
    wa, wb = _title_words(a), _title_words(b)
    return bool(wa and wb) and len(wa & wb) / len(wa | wb) >= 0.75


def _board_jobs(ats, token, s):
    if (ats, token) not in _BOARD_JOBS:
        _LOCAL.one_board = True  # just this board, not the round of discovered ones the search adds (this thread only)
        try:  # the company's whole board, read the same way the search reads it
            _BOARD_JOBS[(ats, token)] = BOARD_READERS[ats]([token], s)
        except Exception:
            _BOARD_JOBS[(ats, token)] = []
        finally:
            _LOCAL.one_board = False
    return _BOARD_JOBS[(ats, token)]


def _get_html(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/605.1.15 "
                                                             "(KHTML, like Gecko) Version/17.0 Safari/605.1.15"})
    with urllib.request.urlopen(req, timeout=20, context=SSL_CTX) as r:
        return r.read(1_500_000).decode("utf-8", errors="replace")


# A posting's page saying it's gone (checked before a resume is tailored, so no tokens go to a closed job)
CLOSED_RE = re.compile(r"no longer (available|accepting applications|open)|job (is )?not found|this job (has )?(expired|"
                       r"closed|been filled)|position (has been|is) (filled|closed)|posting (has )?(closed|expired)|"
                       r"job (posting )?(has been )?(removed|taken down)|isn'?t accepting applications", re.I)


def posting_closed(j):
    """True only when the posting is clearly gone (its application system says so, or its page does); False when it's
    open or it can't tell (a site that turns away automated readers, no network)."""
    if os.environ.get("JH_NO_NETWORK") == "1":
        return False
    import urllib.error
    url = j.get("apply_url") or j.get("url") or ""
    try:
        m = re.search(r"greenhouse\.io/(?:embed/job_app\?for=)?([\w-]+)/jobs/(\d+)", url)
        if m:
            get_json(f"https://boards-api.greenhouse.io/v1/boards/{m.group(1)}/jobs/{m.group(2)}")
            return False
        m = re.search(r"jobs\.lever\.co/([\w-]+)/([0-9a-f-]{36})", url)
        if m:
            get_json(f"https://api.lever.co/v0/postings/{m.group(1)}/{m.group(2)}")
            return False
        m = re.search(r"jobs\.ashbyhq\.com/([\w.%-]+)/([0-9a-f-]{36})", url)
        if m:
            d = get_json(f"https://api.ashbyhq.com/posting-api/job-board/{m.group(1)}")
            return not any(m.group(2) in (x.get("jobUrl") or "") + (x.get("id") or "") for x in d.get("jobs", []))
        page = _get_html(url)
        return bool(CLOSED_RE.search(strip_html(page)[:20000]))
    except urllib.error.HTTPError as e:
        return e.code in (404, 410)
    except Exception:
        return False


POSTING_API_RE = re.compile(r"greenhouse\.io|lever\.co|ashbyhq\.com", re.I)


def final_page(url):
    """(where a link really goes, the start of that page): a list's short link, "go.vansh.nyc/e3", redirects to
    Workday or a company's career site. ('', '') if it can't be read."""
    import import_jobs  # (it imports this module)
    if os.environ.get("JH_NO_NETWORK") == "1":  # tests: never a real request
        return "", ""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": import_jobs.BROWSER_UA}, method="GET")
        with urllib.request.urlopen(req, timeout=15, context=SSL_CTX) as r:
            return r.geturl(), r.read(1_500_000).decode("utf-8", "replace")
    except Exception:
        return "", ""


def final_link(url):
    """Where a link really goes: '' if it can't be read."""
    return final_page(url)[0]


# A company career site on its own address (careers.qualcomm.com, seagatecareers.com...) run by a system where you
# sign in or make an account to apply: told apart by the system's files in the page.
CAREER_WALL_RE = re.compile(r"successfactors\.(com|eu)|jobs2web\.com|\bavature\b|icims\.com|phenompro\.com|phenompeople\.com|"
                            r"eightfold\.ai|myworkdayjobs\.com|taleo\.net|brassring\.com|oraclecloud\.com/hcm|ultipro\.com", re.I)
WALL_NAMES = {"successfactors": "SuccessFactors", "jobs2web": "SuccessFactors", "avature": "Avature", "icims": "iCIMS",
              "phenom": "Phenom", "eightfold": "Eightfold", "myworkday": "Workday", "taleo": "Taleo", "brassring": "BrassRing",
              "oraclecloud": "Oracle", "ultipro": "UKG"}


def career_wall(html):
    """The sign-in system behind a company career page ("SuccessFactors"...), '' if none shows."""
    names = [next(v for k, v in WALL_NAMES.items() if k in m.group(0).lower()) for m in CAREER_WALL_RE.finditer(html or "")]
    return max(set(names), key=names.count) if names else ""  # the one the page mentions most


def with_posting(j, s):
    """A listing with no description of its own (the GitHub lists give a title, a company and a link): the posting
    itself, read from its Greenhouse / Lever / Ashby API, so the checks see its real title, text and date. Its
    company name stays; the posting date is the older of the two (rule: never a posting older than max_age_days)."""
    import import_jobs  # reads one posting from its API (it imports this module, so not at the top)
    link0 = j.get("apply_url") or j["url"]
    if not (POSTING_API_RE.search(link0) or ledger.posting_id(link0) or ACCOUNT_WALL_RE.search(link0)):
        real, page = final_page(link0)  # a short or tracking link: the screen should see Workday, Greenhouse... behind it
        wall = "" if not real or POSTING_API_RE.search(real) or ledger.posting_id(real) else career_wall(page)
        if real and (real.rstrip("/") != link0.rstrip("/") or wall):
            j = {**j, "apply_url": real, "read_posting": bool(ACCOUNT_WALL_RE.search(real) or wall)}
            if wall:  # a company career site that needs an account: skipped now, before its resume is tailored
                j["account_wall"] = wall
    for link in (j.get("apply_url"), j["url"]):
        if not link or not (POSTING_API_RE.search(link) or ledger.posting_id(link)):
            continue
        got = import_jobs.resolve(link)
        if got and got.get("source") in ("Greenhouse", "Lever", "Ashby") and len(got.get("description") or "") > 200:  # its API, not page text
            dates = [d for d in (j.get("posted"), got.get("posted")) if d]
            return {**j, "title": got["title"] or j["title"], "description": got["description"],
                    "location": got.get("location") or j["location"], "posted": min(dates, key=lambda d: to_dt(d) or NOW) if dates else None,
                    "apply_url": j.get("apply_url") or got.get("apply_url"), "read_posting": True}
    return j


def direct_link(j, s):
    """A job-board listing turned into the company's own: the same job on the company's application system (its
    link, location, posting date and description), or the board page's own link to it. Unchanged when neither is
    found; then j["board_only"] is set (Job Hunter can only reach it through the board)."""
    if j.get("source") not in JOB_BOARDS:
        return j
    if DIRECT_RE.search(j.get("apply_url") or ""):
        return {**j, "direct": True}
    key = company_key(j["company"])
    if len(key) >= 3:
        known = [(ats, t) for ats, toks in BOARDS.items() for t in toks if re.sub(r"[^a-z0-9]", "", t) == key]
        for ats, t in known or guess_boards(j["company"]):
            hit = next((x for x in _board_jobs(ats, t, s) if same_title(x["title"], j["title"])
                        and (not j.get("location") or not x.get("location") or location_ok(x["location"], s))), None)
            # the company's version: kept only if it passes the same filters (internship, U.S., recent), scored like
            # every other job, with the listing's own fields underneath anything the company's version lacks
            if hit and score(hit, s) > 0:
                return {**j, **hit, "id": j["id"], "via": j["source"], "direct": True, "score": score(hit, s),
                        "description": hit.get("description") if len(hit.get("description") or "") > 300 else j.get("description", "")}
            if hit:  # the company's own posting is older than the board says (or not U.S., not an internship): the
                return {**j, "own_rejected": True}  # board's copy isn't kept either (rule: never a posting too old)
    if j["source"] != "Adzuna":  # Adzuna answers automated requests with a human check: not even tried
        try:
            links = [html.unescape(u) for u in re.findall(r'href="(https?://[^"]+)"', _get_html(j["url"]))]
        except Exception:
            links = []
        own = next((u for u in links if DIRECT_RE.search(u)), "") or next((u for u in links if ACCOUNT_WALL_RE.search(u)), "")
        if own:
            return {**j, "apply_url": own, "via": j["source"], "direct": bool(DIRECT_RE.search(own))}
    return {**j, "board_only": True}


def src_careerops(c, s):
    """What career-ops (github.com/career-ops-hq/career-ops) found: its company-board searches ([sources.careerops])."""
    import careerops
    return careerops.src(c, s)


# Reading one company's board, whichever sources a search uses (tests and requests may search fewer).
BOARD_READERS = {"greenhouse": src_greenhouse, "lever": src_lever, "ashby": src_ashby,
                 "smartrecruiters": src_smartrecruiters, "workable": src_workable, "rippling": src_rippling,
                 "bamboohr": src_bamboohr, "breezy": src_breezy, "recruitee": src_recruitee}

SOURCES = [
    ("github", src_github), ("greenhouse", src_greenhouse), ("lever", src_lever),
    ("ashby", src_ashby), ("smartrecruiters", src_smartrecruiters), ("workable", src_workable),
    ("rippling", src_rippling), ("bamboohr", src_bamboohr), ("breezy", src_breezy), ("recruitee", src_recruitee),
    ("remoteok", src_remoteok), ("remotive", src_remotive),
    ("arbeitnow", src_arbeitnow), ("jobicy", src_jobicy), ("himalayas", src_himalayas),
    ("themuse", src_themuse), ("hn_whos_hiring", src_hn), ("adzuna", src_adzuna),
    ("careerops", src_careerops),
]


# ---------------------------------------------------------------- filtering
US_STATES = ("alabama alaska arizona arkansas california colorado connecticut delaware florida georgia "
             "hawaii idaho illinois indiana iowa kansas kentucky louisiana maine maryland massachusetts "
             "michigan minnesota mississippi missouri montana nebraska nevada ohio oklahoma oregon "
             "pennsylvania tennessee texas utah vermont virginia washington wisconsin wyoming").split() + [
             "new hampshire", "new jersey", "new mexico", "new york", "north carolina", "north dakota",
             "rhode island", "south carolina", "south dakota", "west virginia", "district of columbia"]
US_CODES = ("al ak az ar ca co ct de fl ga hi id il in ia ks ky la me md ma mi mn ms mo mt ne nv nh nj "
            "nm ny nc nd oh ok or pa ri sc sd tn tx ut vt va wa wv wi wy dc").split()
US_CITIES = ["seattle", "bellevue", "redmond", "kirkland", "san francisco", "sf", "bay area", "san jose",
             "palo alto", "mountain view", "sunnyvale", "santa clara", "menlo park", "cupertino",
             "oakland", "los angeles", "san diego", "irvine", "new york", "nyc", "brooklyn", "boston",
             "austin", "dallas", "houston", "chicago", "denver", "boulder", "atlanta",
             "miami", "portland", "phoenix", "salt lake city", "pittsburgh", "philadelphia",
             "raleigh", "nashville", "minneapolis", "detroit", "columbus", "arlington",
             "mclean", "reston", "baltimore", "charlotte", "st. louis", "kansas city", "madison"]
US_RE = re.compile(r"\b(us|usa|u\.s\.a?\.?|united states|" + "|".join(US_STATES + [re.escape(c) for c in US_CITIES])
                   + r")\b|,\s*("
                   + "|".join(US_CODES) + r")\b", re.I)
# Unambiguous U.S. signals: the country itself, a state name, or ", XX" state code.
US_STRONG_RE = re.compile(r"\b(us|usa|u\.s\.a?\.?|united states|" + "|".join(US_STATES) + r")\b|,\s*("
                          + "|".join(US_CODES) + r")\b", re.I)
NON_US_RE = re.compile(r"\b(canada|uk|united kingdom|europe|eu|emea|india|germany|apac|latam|mexico|brazil|"
                       r"australia|philippines|london|toronto|vancouver|dublin|bangalore|bengaluru|berlin|"
                       r"munich|amsterdam|paris|france|spain|netherlands|poland|portugal|ireland|italy|"
                       r"switzerland|sweden|singapore|japan|israel|england|scotland|wales|oxford|cambridgeshire|"
                       r"manchester|edinburgh|worldwide only)\b", re.I)


VAGUE_PLACE_RE = re.compile(r"^\s*(us|usa|u\.s\.a?\.?|united states( of america)?|remote|remote[ ,-]+(us|usa|united states)|"
                            r"anywhere|multiple locations|various locations)?\s*$", re.I)
# "based in London", "Location: Toronto, Canada", "work from our Dublin office"
PLACE_PHRASE_RE = re.compile(r"\b(?:based|located|locations?|office|offices|work(?:ing)? from|on-?site|position is) ?(?:in|at|:|-)\s*"
                             r"([^.\n;]{2,70})", re.I)


def _foreign(place):
    return bool(NON_US_RE.search(place)) and not US_STRONG_RE.search(place)


def foreign_place(j):
    """Where a job with a vague location ("US", "Remote") really is, when its description says it's outside the
    U.S. ("This internship is based in London"); "" otherwise."""
    if not VAGUE_PLACE_RE.match(j.get("location") or ""):
        return ""
    for m in PLACE_PHRASE_RE.finditer(f"{j.get('title', '')}\n{j.get('description', '')}"):
        if _foreign(m.group(1)):
            return m.group(1).strip()
    return ""


def posting_place(text):
    """The location an application or posting page states ("Location" then "London, England, United Kingdom") when
    it's outside the U.S.; "" when it's in the U.S. or not stated."""
    lines = [l.strip() for l in (text or "").splitlines() if l.strip()]
    for i, line in enumerate(lines[:400]):
        m = re.match(r"^(?:job |work |primary )?locations?\s*[:\-]?\s*(.*)$", line, re.I)
        if not m:
            continue
        place = m.group(1) or (lines[i + 1] if i + 1 < len(lines) else "")
        if place and len(place) < 120 and _foreign(place):
            return place
    return ""


# ---------------------------------------------------------------- eligibility screen
CITIZENSHIP_RE = re.compile(
    r"u\.?s\.? citizen(ship)?\s*(is\s*)?(required|only)|must (be|hold) (a )?u\.?s\.? citizen|"
    r"united states citizen(ship)?\s*(is\s*)?required|requires? (u\.?s\.?|united states) citizenship|"
    r"citizens only|u\.?s\.? persons?( only)?\b.*(required|only|as defined)|must be a u\.?s\.? person|"
    r"\bitar\b|export[- ]controlled|export control (laws|regulations)|"
    r"(green card|permanent resident)s?( holders?)? (only|required)|"
    r"(citizen|permanent resident) of the united states (is )?required|"
    r"(u\.?s\.?|united states) citizenship or (lawful )?(permanent|green card)[^.]{0,60}\b(required|must)", re.I)
SCREENING_RE = re.compile(
    r"security clearance|secret clearance|top secret|\bts/sci\b|\bts-sci\b|public trust|polygraph|"
    r"\bclearable\b|(obtain|maintain|hold)( and maintain)? (an? )?(active )?(security |government |dod )?clearance|"
    r"\bdod\b.*clearance|suitability (determination|investigation)|government background investigation", re.I)
NO_SPONSOR_RE = re.compile(
    r"(not|unable to|cannot|can't|won't|will not|does not|do not|doesn't|don't|no)\s+"
    r"(offer|provide|support|sponsor|consider)\w*\s*(any\s+)?(\w+\s+){0,2}sponsor(ship|ed|ing)?|"
    r"sponsorship (is |will )?not (be )?(available|offered|provided|supported|possible)|"
    r"without (the need for |requiring )?(current or future |future |any )?(visa |employer |employment )?sponsorship|"
    r"not (eligible|able) to sponsor|no (visa|h-?1b|immigration) sponsorship|"
    r"(not|unable to) sponsor (visas|employment|h-?1b)", re.I)
# Accepting F-1 students on CPT/OPT is fine even when there's no H-1B sponsorship.
CPT_OK_RE = re.compile(
    r"\bcpt\b|curricular practical training|optional practical training|stem opt|"
    r"\bopt\b(?![- ]?(in|out|ion|imi))|f-?1 (students?|visa holders?|candidates)|"
    r"students? on (an )?(f-?1|student) visas?", re.I)
NO_CPT_RE = re.compile(
    r"(not|cannot|can't|unable to|does not|do not|doesn't|don't|won't|will not)\s+"
    r"(accept|consider|support|hire|employ)\w*\s+(\w+\s+){0,3}(cpt|opt|f-?1|student visas?)\b|"
    r"\b(cpt|opt|f-?1)\b[^.]{0,40}\bnot (eligible|accepted|considered|supported)|"
    r"not eligible for (cpt|opt)", re.I)
GOV_RE = re.compile(
    r"\b(department of|u\.?s\.? (army|navy|air force|marine|coast guard|space force)|federal (agency|government)|"
    r"government agency|county of|city of|state of [a-z]+ (agency|department)|national (laboratory|lab)\b|"
    r"nasa|noaa|\bnih\b|\bnsa\b|\bcia\b|\bfbi\b|usajobs|public sector|federal civilian|"
    r"\bdod\b|department of defense|intelligence community|"
    r"\b(transit|transportation|port|housing) authority\b|"  # public authorities (the MTA...)
    r"\b(llnl|lanl|ornl|pnnl|nrel|lbnl|inl|srnl)\b|sandia national|argonne|brookhaven national|lawrence (livermore|berkeley))", re.I)


# Postings open to one degree level only ("must be enrolled in an undergraduate degree program"). "Pursuing a BS or MS",
# "Undergraduate/Graduate" and "a Bachelor's degree in CS" (which a master's student has too) are not.
OR_OTHER = r"(?!(?:[^.;]|\.(?=\s?[A-Za-z]\.|\s+or\b|\s*/))" + "{0,60}" + r"(\bor\b|/)\s*(an?\s+)?(master|graduate|ms\b|m\.s|advanced|ph\.?d|higher|above|bachelor|undergrad))"
ENROLLED = r"(must|required to|need to|should)\s+(currently\s+)?be\s+(currently\s+)?(enrolled|pursuing|working towards?)\s+(in\s+)?(an?\s+|your\s+)?"
UNDERGRAD_TITLE_RE = re.compile(r"\bundergrad(uate)?s?\b", re.I)
ANY_GRAD_TITLE_RE = re.compile(r"(?<!under)\bgrad(uate)?s?\b|(?<!under)graduate|master|\bms\b|ph\.?d", re.I)
UNDERGRAD_ONLY_RE = re.compile(
    ENROLLED + r"(undergraduate|bachelor'?s?|b\.?s\.?|ba/bs|bs/ba)\b" + OR_OTHER + "|"
    r"(open|available|limited)\s+(only\s+)?to\s+(current\s+)?undergrad(uate)?s?\b" + OR_OTHER + "|"
    r"undergrad(uate)?\s+(students?|candidates?)\s+only|\brising\s+(sophomore|junior|senior)s?\b|"
    r"\bbachelor[’']?s\s+degree\s+(expected|anticipated)|\b(current|currently an?)\s+undergraduate\s+students?\b" + OR_OTHER + "|"
    r"\bcurrently\s+(pursuing|enrolled in|working towards?)\s+(an?\s+)?(bachelor[’']?s?|undergraduate|b\.?s\.?)\b" + OR_OTHER, re.I)
PHD_ONLY_RE = re.compile(
    ENROLLED + r"(ph\.?d|doctoral|doctorate)\b" + OR_OTHER + "|"
    r"\b(ph\.?d|doctoral)\s+(students?|candidates?)\s+only|"
    r"(open|available|limited)\s+(only\s+)?to\s+(current\s+)?(ph\.?d|doctoral)\s+(students?|candidates?)", re.I)


# "expected graduation in Spring/Summer 2027", "graduating between December 2027 and August 2028", "graduation date of
# December 2027 or later", "plans to graduate in December 2027 or sometime in 2028"
GRAD_AT_RE = re.compile(r"\bgraduat(?:e|es|ing|ion)\b(?: (?:date|timeline|year))?(?: of| in| by| between| from)?\s*(.{0,70})", re.I)


def graduation_mismatch(desc, grad):
    """Why a posting's graduation window leaves you out (grad = your graduation, "2028-05"), or ''. Only windows with a
    year count; "or later" / "or after" / "between X and Y" / a list of terms ("Fall 2027 or Spring/Summer 2028")."""
    try:
        g = datetime.strptime(grad, "%Y-%m")
    except (TypeError, ValueError):
        return ""
    mine = (g.year, g.month)
    season = lambda m: {12: 1, 1: 1, 2: 1, 3: 2, 4: 2, 5: 2, 6: 3, 7: 3, 8: 3, 9: 4, 10: 4, 11: 4}[m]
    for m in GRAD_AT_RE.finditer(desc or ""):
        chunk = re.split(r"[.;]", m.group(1))[0]
        terms = title_terms(chunk)
        if not terms or not TERM_TOKEN_RE.match(chunk.lstrip(" :–-")):
            continue
        keys = [(y, mo) for y, mo, _ in terms]
        if re.search(r"\bor (later|after)\b|\band (later|beyond)\b|\bor beyond\b", chunk, re.I):
            if mine < min(keys):
                return f"graduation window starts {terms[0][2]}, you graduate {g:%B %Y}"
            continue
        if re.search(r"\bor (earlier|before)\b|\bby\b", m.group(0), re.I):
            if mine > max(keys):
                return f"graduation by {terms[-1][2]}, you graduate {g:%B %Y}"
            continue
        if re.search(r"\bbetween\b|\bthrough\b|\b(and|to)\b", chunk, re.I) and len(keys) >= 2 and not re.search(r"\bor\b", chunk, re.I):
            if not (keys[0] <= mine <= keys[-1] or (keys[0][0], season(keys[0][1])) <= (mine[0], season(mine[1])) <= (keys[-1][0], season(keys[-1][1]))):
                return f"graduation between {terms[0][2]} and {terms[-1][2]}, you graduate {g:%B %Y}"
            continue
        # a list of terms or years: your graduation has to be one of them (the same season and year, or the same year
        # when only a year is named)
        bare_years = {int(y) for y in re.findall(r"\b(20\d\d)\b", chunk)}
        if any(y == mine[0] and season(mo) == season(mine[1]) for y, mo in keys) or (not keys and mine[0] in bare_years):
            continue
        if mine[0] in bare_years and re.search(r"sometime in|any time in|anytime in|\bin (20\d\d)\b", chunk, re.I):
            continue
        return f"graduation in {', '.join(t[2] for t in terms)}, you graduate {g:%B %Y}"
    return ""


def degree_mismatch(j, level):
    """Why the posting isn't open to your degree level ("bachelors" | "masters" | "phd"), or ''."""
    title, text = j["title"], f"{j['title']}. {j.get('description', '')}"
    if level != "bachelors":
        if UNDERGRAD_TITLE_RE.search(title) and not ANY_GRAD_TITLE_RE.search(title):
            return "only for undergraduates (the title says so)"
        m = UNDERGRAD_ONLY_RE.search(text)
        if m:
            return f"only for undergraduates (\"{m.group(0)[:50].strip()}\")"
    if level != "phd":
        m = PHD_ONLY_RE.search(text)
        if m:
            return f"only for PhD students (\"{m.group(0)[:50].strip()}\")"
    return ""


ACCOUNT_WALL_RE = re.compile(
    r"myworkdayjobs\.com|myworkdaysite\.com|\.wd\d+\.myworkday|workday\.com/.*/job|taleo\.net|icims\.com|"
    r"successfactors\.(com|eu)|jobs\.sap\.com|oraclecloud\.com/hcmui|brassring\.com|ultipro\.com|"
    r"recruiting\.adp\.com|workforcenow\.adp\.com|avature\.net|phenompeople\.com|"
    r"lifeattiktok\.com|careers\.tiktok\.com|jobs\.bytedance\.com|joinbytedance\.com|"  # TikTok: sign in to apply
    r"amazon\.jobs", re.I)  # Amazon: sign in with an Amazon account to apply


# a role on a military base, or for the Department of War (DoD's other name since 2025)
MILITARY_RE = re.compile(r"\b(air force base|afb|naval (air )?station|joint base|army (garrison|base)|marine corps (base|air station)|"
                         r"space force base|department of war)\b", re.I)


# uranium enrichment / nuclear fuel: export-controlled technology (10 CFR 810), even when the posting doesn't say so
NUCLEAR_RE = re.compile(r"uranium enrichment|enrich(ing|ment of)? uranium|enriched uranium|\bhaleu\b|nuclear fuel (production|enrichment|cycle)|"
                        r"produce nuclear fuel", re.I)


def screen(j, cfg) -> str:
    """Returns a reason to skip the job (citizenship, screening, no sponsorship, government), or ''."""
    e = cfg.get("eligibility", {})
    title, company = j["title"].lower(), j["company"].lower()
    text = f"{j['title']} {j['company']} {j['description']}"
    url = j["url"].lower()
    spon = j.get("sponsorship", "").lower()
    away = foreign_place(j)
    if away:
        return f"outside the U.S. (the posting says {away[:50]})"
    if e.get("skip_account_walls", True):
        m = ACCOUNT_WALL_RE.search(f"{j['url']} {j.get('apply_url', '')}")
        if m:
            return f"account required to apply (\"{m.group(0)}\")"
        if j.get("account_wall"):
            return f"account required to apply (its career site runs on {j['account_wall']})"
    if e.get("skip_government", True):
        if re.search(r"\.(gov|mil)(/|$)", url) or GOV_RE.search(f"{title} {company}"):
            return "government employer"
        m = MILITARY_RE.search(f"{j['title']} {j['location']}") or re.search(r"\bDoW\b", j["title"])  # "DoW": its own spelling
        if m:
            return f"government employer (a military role: \"{m.group(0)}\")"
        defense = [c.lower() for c in e.get("defense_contractors", [])]
        if any(re.search(rf"\b{re.escape(c)}\b", company) for c in defense):
            return "defense contractor (security screening)"
    if e.get("skip_citizenship_required", True):
        m = NUCLEAR_RE.search(text)
        if m:
            return f"export-controlled work (\"{m.group(0)[:40]}\"): F-1 students usually can't be cleared"
        if "citizenship" in spon:
            return "U.S. citizenship required (listing)"
        m = CITIZENSHIP_RE.search(text)
        if m:
            return f"U.S. citizenship / U.S. person required (\"{m.group(0)[:40]}\")"
    if e.get("skip_security_screening", True):
        m = SCREENING_RE.search(text)
        if m:
            return f"security screening / clearance (\"{m.group(0)[:40]}\")"
    if e.get("skip_no_sponsorship", True):
        m = NO_CPT_RE.search(text)
        if m:
            return f"does not accept CPT/OPT (\"{m.group(0)[:40]}\")"
        cpt_ok = bool(CPT_OK_RE.search(text))
        if not cpt_ok:  # no sponsorship is fine as long as they take CPT/OPT students
            if "does not offer sponsorship" in spon or "no sponsorship" in spon:
                return "does not sponsor, CPT/OPT not mentioned (listing)"
            m = NO_SPONSOR_RE.search(text)
            if m:
                return f"does not sponsor, CPT/OPT not mentioned (\"{m.group(0)[:40]}\")"
    if e.get("degree_level"):
        why = degree_mismatch(j, e["degree_level"])
        if why:
            return why
    grad = graduation_mismatch(j.get("description", ""), e.get("graduation"))
    if grad:
        return f"not your graduation date ({grad})"
    early = description_start(j.get("description", ""), cfg.get("search", {}))
    if early:
        return f"starts {early}, before you're available (the posting's start date)"
    return ""


def hard_stop(j, cfg=None) -> str:
    """The checks an Apply tap of your own never skips (everything else in screen() is skipped for it): a site that
    needs an account (Job Hunter never makes accounts), U.S. citizenship / U.S. person / permanent residency,
    a security clearance, export-controlled work. Returns the reason, or ''."""
    text = f"{j.get('title', '')} {j.get('company', '')} {j.get('description', '')}"
    m = ACCOUNT_WALL_RE.search(f"{j.get('url', '')} {j.get('apply_url', '')}")
    if m:
        return f"account required to apply (\"{m.group(0)}\")"
    if j.get("account_wall"):
        return f"account required to apply (its career site runs on {j['account_wall']})"
    m = NUCLEAR_RE.search(text)
    if m:
        return f"export-controlled work (\"{m.group(0)[:40]}\"): F-1 students usually can't be cleared"
    if "citizenship" in (j.get("sponsorship") or "").lower():
        return "U.S. citizenship required (listing)"
    m = CITIZENSHIP_RE.search(text)
    if m:
        return f"U.S. citizenship / U.S. person required (\"{m.group(0)[:40]}\")"
    m = SCREENING_RE.search(text)
    if m:
        return f"security screening / clearance (\"{m.group(0)[:40]}\")"
    return ""


SPONSOR_YES_RE = re.compile(
    r"(will|can|does|do|is able to|are able to|happy to)\s+(offer|provide|support|sponsor)\w*\s+(\w+\s+){0,2}sponsorship|"
    r"(visa|h-?1b|immigration) sponsorship (is |will be )?(available|offered|provided)|sponsorship (is )?available", re.I)
UNPAID_RE = re.compile(r"\bunpaid\b|\bno (pay|compensation|salary|stipend)\b|\bvolunteer (position|role|internship)\b|"
                       r"\bfor academic credit only\b|\bnot (a )?paid\b", re.I)
PAID_RE = re.compile(r"\bpaid (internship|co-?op|position|role)\b|\bhourly (rate|pay|wage)\b|\bstipend\b|\bpay range\b|"
                     r"\bcompensation\b|\bsalary\b|\$\s?\d", re.I)
PAY_AMOUNT_RE = re.compile(r"\$\s?\d[\d,.]*\s?(?:k|K)?(?:\s?[-–]\s?\$?\s?\d[\d,.]*\s?(?:k|K)?)?(?:\s?USD)?"
                           r"(?:\s?(?:/|per|an|a)\s?(?:hr|hour|yr|year))?")


def work_facts(j) -> dict:
    """What the posting says about CPT/OPT, visa sponsorship, U.S. citizenship and pay, in plain words, for the job
    details and alerts. {"cpt_opt", "sponsorship", "citizenship", "pay", "citizens_only": bool}.
    cpt_opt is the one that decides for an F-1 student: "Accepted" / "Not accepted" / "Unclear: ..." / "Not mentioned"."""
    text = f"{j.get('title', '')} {j.get('description', '')}"
    spon = (j.get("sponsorship") or "").lower()
    cpt = bool(CPT_OK_RE.search(text))
    if NO_CPT_RE.search(text):
        sponsorship = "Doesn't accept CPT/OPT students"
    elif NO_SPONSOR_RE.search(text) or "no sponsorship" in spon or "does not offer sponsorship" in spon:
        sponsorship = "No visa sponsorship, but CPT/OPT students welcome" if cpt else "No visa sponsorship"
    elif SPONSOR_YES_RE.search(text) or "offers sponsorship" in spon:
        sponsorship = "Offers visa sponsorship"
    elif cpt:
        sponsorship = "CPT/OPT students welcome"
    else:
        sponsorship = "Not mentioned"
    no_sponsor = bool(NO_SPONSOR_RE.search(text)) or "no sponsorship" in spon or "does not offer sponsorship" in spon
    cpt_opt = ("Not accepted" if NO_CPT_RE.search(text) else "Accepted" if cpt
               else "Unclear: says no sponsorship, CPT/OPT not mentioned" if no_sponsor else "Not mentioned")
    citizens = "citizenship" in spon or bool(CITIZENSHIP_RE.search(text)) or bool(NUCLEAR_RE.search(text))
    if citizens:
        citizenship = "U.S. citizens / U.S. persons only"
    elif SCREENING_RE.search(text):
        citizenship = "Security clearance needed"
        citizens = True
    else:
        citizenship = "No citizenship requirement mentioned"
    if UNPAID_RE.search(text):
        pay = "Unpaid"
    elif m := PAY_AMOUNT_RE.search(j.get("description") or ""):
        pay = f"Paid ({m.group(0).strip()})"
    elif PAID_RE.search(text):
        pay = "Paid (amount not listed)"
    else:
        pay = "Not mentioned"
    return {"cpt_opt": cpt_opt, "sponsorship": sponsorship, "citizenship": citizenship, "pay": pay, "citizens_only": citizens}


# Sites that turn away automated browsers or ask "are you human?": their applications end up in Needs you (rule 1)
HUMAN_CHECK_RE = re.compile(r"smartrecruiters\.com|adzuna\.|bamboohr\.com", re.I)


def human_check_site(j):
    return bool(HUMAN_CHECK_RE.search(f"{j['url']} {j.get('apply_url') or ''}"))


def max_age(s):
    """Only jobs posted within this window (default 5 days)."""
    if "max_age_days" in s:
        return timedelta(days=float(s["max_age_days"]))
    return timedelta(hours=float(s.get("max_age_hours", 120)))


LOCATION_LINE_RE = re.compile(r"\blocation\s*[:\-–]\s*([^\n.;]{2,80})", re.I)


def place_text(j):
    """The job's location, plus the posting's own "Location: Remote - United States or Canada" line when the location
    field is only a region ("North America", "Remote") and that line names the U.S."""
    loc = j.get("location") or ""
    if US_RE.search(loc):
        return loc
    m = LOCATION_LINE_RE.search(j.get("description") or "")
    return f"{loc}; {m.group(1).strip()}" if m and US_RE.search(m.group(1)) else loc


def location_ok(location, s, allow_blank=False) -> bool:
    """True when the location passes [search] us_only / strict_us / locations. allow_blank: a job you brought
    yourself with no location listed is kept (the resume skill checks the posting itself)."""
    locs = [l.lower() for l in s.get("locations", [])]
    loc = (location or "").lower()
    strict = s.get("us_only") and s.get("strict_us", True)
    if strict and not loc:
        return allow_blank  # no location given: can't confirm it's a U.S. job
    if loc and (locs or s.get("us_only")):
        ok = any(re.search(rf"\b{re.escape(l)}\b", loc) for l in locs)
        if s.get("us_only") and not ok:
            us = US_RE.search(loc)
            if us and NON_US_RE.search(loc) and not US_STRONG_RE.search(loc):
                ok = False  # e.g. "Cambridge, United Kingdom": a foreign country beats a bare city name
            elif us:
                ok = True  # includes a U.S. location (multi-location listings count)
            else:  # e.g. just "Remote": only allowed when strict_us = false and no other country is named
                ok = not strict and bool(re.search(r"\bremote\b", loc)) and not NON_US_RE.search(loc)
        return ok
    return True


def score(j, s) -> int:
    title = j["title"].lower()
    if not title or not j["url"]:
        return 0
    if COLLECT["all"]:  # keep every early-career job whatever its age, place or field; only senior titles leave
        if SENIOR_RE.search(j["title"]) or not (j["source"].startswith(("GitHub", "Adzuna")) or title_ok(j["title"], s)):
            return 0
        blob = f"{title} {j['description'].lower()}"
        pats = [re.compile(rf"\b{re.escape(k.lower())}(s|es|ship|ships)?\b") for k in s.get("keywords", [])]
        return 1 + sum(3 for p in pats if p.search(title)) + sum(1 for p in pats if p.search(blob))
    if not title_ok(j["title"], s):
        return 0
    if not location_ok(place_text(j), s):
        return 0
    if j["posted"]:
        if NOW - datetime.fromisoformat(j["posted"]) > max_age(s):
            return 0
    blob = f"{title} {j['description'].lower()}"
    pats = [re.compile(rf"\b{re.escape(k.lower())}(s|es|ship|ships)?\b") for k in s.get("keywords", [])]
    return sum(3 for p in pats if p.search(title)) + sum(1 for p in pats if p.search(blob))


def same_job_key(j) -> str:
    """Company + title, ignoring case, punctuation and "(Summer 2027)"-style suffixes, so the same
    internship listed on two sites (different links) is recognised as one job."""
    title = re.sub(r"\([^)]*\)", "", j["title"].lower())
    norm = lambda x: re.sub(r"[^a-z0-9]+", " ", x).strip()
    company = re.sub(r"[^a-z0-9]+", "", j["company"].lower())
    return "ct:" + company + "|" + norm(title)


def md(x) -> str:
    return (x or "").replace("|", "\\|").replace("\n", " ")


# ---------------------------------------------------------------- ranking against your profile
RESEARCH_RE = re.compile(r"\bresearch", re.I)
TECH_ROLE_RE = re.compile(
    r"software|developer|engineer|engineering|\bswe\b|\bsde\b|full[- ]?stack|back[- ]?end|front[- ]?end|"
    r"data (scien|engineer|analy)|machine learning|\bml\b|\bai ?/ ?ml\b|\bai (engineer|developer|research)|applied ai|"
    r"cloud|devops|platform eng|"
    r"infrastructure|solutions? (architect|engineer)|mobile|android|\bios\b|security engineer|sre|"
    r"site reliability|computer vision|nlp|data platform|analytics engineer", re.I)

# friendly names for why a job was skipped (shown in the dashboard and reports)
SKIP_CATEGORY = [
    ("government employer", "Government agency"),
    ("defense contractor", "Defense contractor"),
    ("U.S. citizenship", "U.S. citizenship required"),
    ("security screening", "Security clearance / screening"),
    ("does not accept CPT/OPT", "Doesn't accept CPT/OPT"),
    ("does not sponsor", "No sponsorship (CPT/OPT not mentioned)"),
    ("account required", "Needs an account (Workday etc.)"),
    ("outside the U.S.", "Outside the U.S."),
    ("only for undergraduates", "Not open to your degree level"),
    ("only for PhD", "Not open to your degree level"),
    ("starts ", "Starts before you're available"),
    ("not your graduation date", "Not your graduation date"),
    ("export-controlled", "U.S. citizenship required"),
]


HARDWARE_RE = re.compile(r"\b(electrical|analog|mixed[- ]signal|\bams\b|rf\b|optics|optical|photonic|mechanical|aerospace|"
                         r"civil|chemical|manufacturing engineer|design verification|asic|fpga|pcb|hardware|qpu|"
                         r"aerodynamic|structural|propulsion|thermal|avionics)", re.I)
SOFTWARE_IN_TITLE_RE = re.compile(r"software|firmware|embedded|data|machine learning|\bml\b|\bai\b|security|cyber|cloud|"
                                  r"developer|computer vision|platform|backend|frontend|full[- ]?stack", re.I)


def hardware_only(title):
    """A hardware / non-software engineering title ("AMS Design Verification Engineer", "Optics Engineering Intern"),
    not one with software, data or ML in it ("Embedded Software", "Hardware Security" stays)."""
    return bool(HARDWARE_RE.search(title)) and not SOFTWARE_IN_TITLE_RE.search(title)


def skip_category(reason):
    for prefix, label in SKIP_CATEGORY:
        if reason.startswith(prefix):
            return label
    return reason.split(" (")[0]


def profile_fit(j, sel):
    """How well a job matches your profile: keyword score + skills from the master bank + role type."""
    text = f"{j['title']} {j['description']}".lower()
    def hits(words):
        return [w for w in words if re.search(rf"(?<![a-z0-9]){re.escape(w.lower())}(?![a-z0-9])", text)]
    core, extra = hits(sel.get("core_skills", [])), hits(sel.get("other_skills", []))
    title = j["title"].lower()
    role = sum(4 for r in sel.get("preferred_roles", []) if re.search(rf"\b{re.escape(r.lower())}", title))
    tech = 6 if TECH_ROLE_RE.search(j["title"]) else 0
    return j["score"] + 2 * len(core) + len(extra) + min(role, 8) + tech, core + extra


FAST_SOURCES = ("github", "adzuna", "careerops")  # quick to read: the hourly new-job check (watch.py) uses only these


class _Quiet:
    """progress, silenced: the hourly check runs beside an apply time without touching its run on the dashboard."""
    def __getattr__(self, name):
        return lambda *a, **k: None


def main(cfg=None, pool=False, fast=False, only=None):
    """cfg: settings with a request's changes (import_jobs.py: "search for 1 data science internship in Boston"):
    [selection] top_n, focus_terms (roles or skills the job must mention) and focus_location.
    pool: return every eligible match, not just the top N (shortlist.py ranks them into your top list).
    fast: the hourly new-job check (watch.py): only the quick sources (the GitHub lists, Adzuna's last day), only
    postings never seen before, and quietly (no report, no run on the dashboard, no quiet-site counts).
    only: just these sources ({"careerops"}: careerops.py's own search), with no report or source counts.
    Returns (picked, skipped) where skipped jobs carry skip_category / skip_reason."""
    cfg = cfg or tomllib.loads((ROOT / "config.toml").read_text())
    P = _Quiet() if fast else progress
    b = cfg.get("browse", {})
    COLLECT.update(all=bool(pool and b.get("collect_all", False)), max_age_days=int(b.get("max_age_days", 30)))
    ASHBY_LIST.update(enabled=bool(cfg.get("sources", {}).get("ashby_list", {}).get("enabled", False)))
    s, src_cfg = cfg["search"], cfg.get("sources", {})
    DATA.mkdir(exist_ok=True)
    REPORTS.mkdir(exist_ok=True)

    seen_path = DATA / "seen.json"
    seen = json.loads(seen_path.read_text()) if seen_path.exists() else {}
    BOARDS.clear(); BOARDS.update(load_boards())
    DISCOVERY.clear(); DISCOVERY.update(cfg.get("discovery", {}))
    boards_before = {a: len(v) for a, v in BOARDS.items()}

    P.ensure_run()
    P.stage("find", "running")
    P.event("find", "Searching job sources")
    all_jobs, counts = [], {}
    for key, fn in SOURCES:
        if only and key not in only:
            continue  # a search of one source (careerops.py)
        c0 = src_cfg.get(key)
        # company application systems always run: boards discovered from the GitHub lists are checked too
        if key != "github" and key not in BOARD_PATTERNS and (
                not c0 or (isinstance(c0, dict) and c0.get("enabled") is False)):
            continue  # turned off in config.toml
        if fast and key not in FAST_SOURCES:
            continue  # the hourly check: only the quick sources
        if fast and key == "adzuna" and isinstance(c0, dict):
            src_cfg = {**src_cfg, "adzuna": {**c0, "max_days_old": 1, "pages_per_search": 1}}
        P.current(step=f"Searching {key}")
        try:
            got = fn(src_cfg.get(key), s)
        except Exception as e:
            ERRORS.append(f"{key}: {e}")
            got = []
        if got:
            P.event("find", f"{key}: {len(got)} postings")
        c = src_cfg.get(key)
        if got or (c and not (isinstance(c, dict) and c.get("enabled") is False)):
            counts[key] = len(got)
        all_jobs.extend(got)
        discover_boards(got)  # GitHub lists run first, so their boards are checked in this same run

    # one entry per job; when several sources list it, keep the richest version that passes your
    # filters (full description, direct application form). Versions in other locations don't count.
    groups, order = {}, []
    richness = lambda x: (len(x.get("description", "")) > 300, x["source"] in ("Greenhouse", "Lever", "Ashby"))
    # Listings without a posting date: age counts from the first time we saw them.
    fs_path = DATA / "first_seen.json"
    first_seen = json.loads(fs_path.read_text()) if fs_path.exists() else {}
    applied = ledger.index()
    already_applied = 0
    known = set(first_seen)
    for j in all_jobs:
        j["id"] = hashlib.sha1(j["url"].strip().lower().encode()).hexdigest()
        j["first_seen"] = first_seen.setdefault(j["id"], NOW.isoformat())
        if not j.get("posted"):
            j["posted"], j["posted_estimated"] = first_seen[j["id"]], True
    fs_cutoff = NOW - timedelta(days=30)
    fs_path.write_text(json.dumps({k: v for k, v in first_seen.items() if datetime.fromisoformat(v) > fs_cutoff}))
    if fast:
        all_jobs = [j for j in all_jobs if j["id"] not in known]  # only postings never seen before
    by_posting = {}  # the same posting under two links or titles (".../<id>" and ".../<id>/application") is one job
    for j in all_jobs:
        if ledger.in_index(applied, j["company"], j["title"], j["url"]):
            already_applied += 1
            if not COLLECT["all"]:
                continue  # never apply to the same job twice
            j["taken"] = True  # collect_all: it stays in Browse jobs, labelled applied, and never goes to an apply run
        k = same_job_key(j)
        pid = ledger.posting_id(j["url"])
        k = by_posting.setdefault(pid, k) if pid else k
        if (j["id"] in seen or k in seen) and not COLLECT["all"]:
            continue  # with [browse] collect_all your top list (data/pool.json) remembers jobs: a "seen" mark from the
            # older, stricter screen (account sites like Microsoft's, a field or place it skipped) must not hide one
        if k not in groups:
            groups[k] = []
            order.append(k)
        j["score"] = score(j, s)
        groups[k].append(j)

    sel = cfg.get("selection", {})
    stats = {"scanned": len(all_jobs), "already_seen": 0, "filtered": 0, "already_applied": already_applied,
             "max_age_days": max_age(s).days}
    stats["already_seen"] = 0 if COLLECT["all"] else sum(1 for j in all_jobs if j.get("id") in seen or same_job_key(j) in seen)
    eligible, keys_this_run, skipped = [], set(), []
    _BOARD_JOBS.clear()
    _GUESSED.clear()
    chosen = {k: max(ps, key=richness) for k in order if (ps := [x for x in groups[k] if x["score"] > 0])}
    lookups = [k for k in order if k in chosen and chosen[k]["source"] in JOB_BOARDS][:int(sel.get("max_board_lookups", 150))]
    if lookups:  # job-board listings: the company's own posting, looked up WORKERS at a time
        P.current(step=f"Finding the company's own application for {len(lookups)} job-board listing(s)")
        for k, got, err in run_each(lambda k: direct_link(chosen[k], s), lookups):
            if err is None and got.get("own_rejected"):
                del chosen[k]
            elif err is None:
                chosen[k] = got
    # listings with no text of their own (the GitHub lists): their real posting, so a "Software Engineer Intern" that
    # is really "(Winter 2027)", or "Bachelor's degree expected", or first posted in 2024, is caught like any other
    bare = [k for k in order if k in chosen and chosen[k]["source"].startswith(("GitHub", "career-ops"))
            and not (chosen[k].get("description") or "").strip()][:int(sel.get("max_posting_reads", 250))]
    if bare:
        P.current(step=f"Reading the posting for {len(bare)} listing(s) that came without one")
        for k, got, err in run_each(lambda k: with_posting(chosen[k], s), bare):
            if err is None and got.get("read_posting"):
                got["score"] = score(got, s)
                if got["score"] > 0:
                    chosen[k] = got
                else:
                    del chosen[k]  # too old, not U.S., or not an internship once its posting is read
            elif err is None and got.get("apply_url") != chosen[k].get("apply_url"):
                chosen[k] = got  # where its short link leads (SmartRecruiters, amazon.jobs...): the checks see it
    for dup_key in order:
        if dup_key not in chosen:
            stats["filtered"] += 1  # not an internship/co-op, not U.S., too old, or no keyword match
            continue
        j = chosen[dup_key]
        if j.get("via") or j.get("board_only"):
            if j.get("direct") and j.get("via"):
                stats["direct_links"] = stats.get("direct_links", 0) + 1
            if not COLLECT["all"] and not location_ok(place_text(j), s, allow_blank=not j.get("direct")):
                stats["filtered"] += 1  # the company's own posting is outside the U.S.
                continue
        why = screen(j, cfg)
        if why and COLLECT["all"]:  # kept for Browse jobs, with the reason as a note (applying still checks it)
            j["eligibility_note"], why = why, ""
        if why:
            j["skip_category"], j["skip_reason"] = skip_category(why), why
            skipped.append(j)
            seen[j["id"]] = NOW.isoformat()  # don't re-check it every run
            keys_this_run.add(dup_key)
            continue
        j["fit_score"], j["matched_skills"] = profile_fit(j, sel)
        j["kind"] = "research" if RESEARCH_RE.search(j["title"]) else "technical"
        focus, place = sel.get("focus_terms") or [], sel.get("focus_location") or ""
        if focus and not any(re.search(rf"(?<![a-z]){re.escape(t.lower())}", f"{j['title']} {j['description']}".lower()) for t in focus):
            j["off_focus"] = "not the role you asked for (" + ", ".join(focus) + ")"
        elif place and not re.search(rf"\b{re.escape(place.lower())}", j["location"].lower()):
            j["off_focus"] = f"not in {place}"
        eligible.append(j)
        keys_this_run.add(dup_key)

    # pick the best matches: top N overall, at most M research internships, the rest technical roles
    top_n, max_research = int(sel.get("top_n", 20)), int(sel.get("max_research", 5))
    if pool:
        top_n = max_research = 10 ** 6
    last = sel.get("human_check_sites_last", True)  # jobs on sites that block automated browsers go after the rest
    proven = ledger.proven_sites() if sel.get("proven_sites_first", True) else {}  # ...and ones where it has worked go first
    eligible.sort(key=lambda j: (not (last and human_check_site(j)), ledger.on_proven_site(j, proven), j["fit_score"],
                                 j["posted"] or ""), reverse=True)
    new, held_back, n_research = [], [], 0
    for j in eligible:
        if j.get("off_focus"):  # not marked seen: it competes again in your normal runs
            j["skip_category"], j["skip_reason"] = "Not what you asked for", j["off_focus"]
            held_back.append(j)
            continue
        if not COLLECT["all"] and j["kind"] == "technical" and (not TECH_ROLE_RE.search(j["title"]) or hardware_only(j["title"])):
            j["skip_category"], j["skip_reason"] = "Not a technical role", j["title"]
            skipped.append(j); seen[j["id"]] = NOW.isoformat()
            continue
        if j["kind"] == "research" and n_research >= max_research:
            j["skip_category"], j["skip_reason"] = f"Research limit ({max_research}) reached", f"fit {j['fit_score']}"
            held_back.append(j)
            continue
        if len(new) >= top_n:
            j["skip_category"], j["skip_reason"] = f"Not in this run's top {top_n}", f"fit {j['fit_score']}"
            held_back.append(j)
            continue
        new.append(j)
        n_research += j["kind"] == "research"
    # held-back jobs are NOT marked seen: they compete again next run (until they're too old)
    screened = {}
    for j in skipped + held_back:
        screened.setdefault(j["skip_category"], []).append(j)
    sel_info = {"eligible": len(eligible), "picked": len(new), "research": n_research,
                "technical": len(new) - n_research, "held_back": len(held_back), "top_n": top_n, "max_research": max_research}
    if fast or only:  # the hourly check / one source's search: remember what it screened out, nothing else
        for j in new if not pool else []:
            seen[j["id"]] = NOW.isoformat()
        seen_path.write_text(json.dumps({k: v for k, v in seen.items()
                                         if datetime.fromisoformat(v) > NOW - timedelta(days=90)}))
        (DATA / "boards.json").write_text(json.dumps(BOARDS, indent=1))
        return new, skipped + held_back
    (DATA / "screened.json").write_text(json.dumps({
        "time": NOW.isoformat(), "stats": {**stats, "not_eligible": len([j for j in skipped]), **sel_info},
        "items": [{"title": j["title"], "company": j["company"], "url": j["url"], "location": j["location"],
                   "source": j["source"], "category": j["skip_category"], "reason": j["skip_reason"]}
                  for j in skipped + held_back]}, indent=1))

    # remember what we reported, forget entries older than 90 days
    for j in new if not pool else []:  # the top list keeps its own (data/pool.json): your next search still finds them
        seen[j["id"]] = NOW.isoformat()
        seen[same_job_key(j)] = NOW.isoformat()
    cutoff = NOW - timedelta(days=90)
    seen = {k: v for k, v in seen.items() if datetime.fromisoformat(v) > cutoff}
    seen_path.write_text(json.dumps(seen))
    if not pool:  # the top list keeps its own file (data/pool.json)
        (DATA / "latest_jobs.json").write_text(json.dumps(new, indent=2))
    try:
        import housekeeping
        housekeeping.source_check(counts)  # a site quiet several days in a row gets an alert
        quiet = housekeeping.quiet_sites()
    except Exception:
        quiet = []
    (DATA / "sources.json").write_text(json.dumps({"time": NOW.isoformat(), "counts": counts,
                                                   "boards": {a: len(v) for a, v in BOARDS.items()},
                                                   "errors": len(ERRORS), "quiet": quiet}))
    (DATA / "boards.json").write_text(json.dumps(BOARDS, indent=1))
    found = {a: len(v) - boards_before.get(a, 0) for a, v in BOARDS.items()}

    local = datetime.now().astimezone()
    lines = [f"# Job report — {local:%A %b %d, %Y %I:%M %p}", "",
             f"**{len(new)} new matching jobs** out of {len(all_jobs)} scanned "
             f"across {len(counts)} sources.", "",
             f"{len(eligible)} eligible matches → picked the best {len(new)}: "
             f"{n_research} research (max {max_research}) and {len(new) - n_research} technical.", ""]
    if new:
        lines += ["| # | Fit | Type | Title | Company | Location | Posted | Source |",
                  "|---|---|---|---|---|---|---|---|"]
        for i, j in enumerate(new, 1):
            posted = datetime.fromisoformat(j["posted"]).astimezone().strftime("%b %d %H:%M") if j["posted"] else "—"
            lines.append(f"| {i} | {j['fit_score']} | {j['kind']} | [{md(j['title'])}]({j['url']}) | {md(j['company'])} "
                         f"| {md(j['location'])[:60]} | {posted} | {j['source']} |")
    if screened:
        lines += ["", f"## Skipped for eligibility ({sum(map(len, screened.values()))})", ""]
        for why, js in sorted(screened.items(), key=lambda kv: -len(kv[1])):
            lines.append(f"- **{why}** ({len(js)}): " + "; ".join(
                f"[{md(x['title'])} @ {md(x['company'])}]({x['url']})" for x in js[:8])
                + (f" (+{len(js) - 8} more)" if len(js) > 8 else ""))
    lines += ["", "## Jobs scanned per source", ""]
    lines += [f"- {k}: {v}" for k, v in counts.items()]
    lines += ["", "## Company job boards known", ""] + [
        f"- {a}: {len(v)} boards ({found[a]} new this run)" for a, v in BOARDS.items()]
    if ERRORS:
        lines += ["", "## Errors", ""] + [f"- {e}" for e in ERRORS]

    report = REPORTS / f"jobs_{local:%Y-%m-%d_%H%M}.md"
    report.write_text("\n".join(lines) + "\n")
    (DATA / "latest_report.txt").write_text(str(report))
    print(f"{len(new)} new jobs -> {report}")
    print(f"picked {len(new)} of {len(eligible)} eligible: {n_research} research, {len(new) - n_research} technical")
    if skipped:
        print(f"{len(skipped)} skipped for eligibility (citizenship / screening / sponsorship / government)")
    if ERRORS:
        print(f"{len(ERRORS)} source errors (listed in the report)")
    for cat, js in sorted(screened.items(), key=lambda kv: -len(kv[1])):
        P.event("find", f"Skipped {len(js)}: {cat}", level="warn" if "top" not in cat and "limit" not in cat else "info")
    P.set_counts(scanned=len(all_jobs), eligible=len(eligible), picked=len(new), research=n_research,
                        not_eligible=len(skipped), held_back=len(held_back))
    P.set_field("selection", sel_info)
    summary = (f"{len(all_jobs)} postings scanned, {len(eligible)} eligible, picked {len(new)} "
               f"({n_research} research, {len(new) - n_research} technical)")
    P.event("find", summary, level="ok")
    P.stage("find", "done", summary)
    P.current()
    return new, skipped + held_back


if __name__ == "__main__":
    main()
