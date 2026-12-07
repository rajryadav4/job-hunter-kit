"""The Ashby company list: U.S. companies on Ashby that are hiring now, searched every run.

Ashby (the hiring system many startups use) has a public job board API for each company:
    https://api.ashbyhq.com/posting-api/job-board/{company}?includeCompensation=true
It returns every live job with its place, pay range and posting date, in one request. This script checks a list of
candidate companies against it and keeps the ones with at least one U.S. job posted in the last [sources.ashby_list]
active_days (90), so the search reads only boards that are alive.

Candidates come from: the companies already in ashby_companies.json, the boards Job Hunter discovered
(data/boards.json), the Ashby links in the GitHub internship lists, career-ops' portals.yml, and the public LastRound AI
ATS directory (datahub.io, a CSV of companies by hiring system).

    .venv/bin/python ashby_list.py            # check every candidate and rewrite ashby_companies.json
    .venv/bin/python ashby_list.py --search   # read every company on the list now and add what's new to your matches
    .venv/bin/python ashby_list.py --stats    # what the current list holds

The daily search reads the list too when [sources.ashby_list] enabled = true; a list older than recheck_days is
checked again first (a few minutes), so companies that stopped hiring leave and new ones join.
"""
import csv
import io
import json
import re
import sys
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LIST = ROOT / "ashby_companies.json"
API = "https://api.ashbyhq.com/posting-api/job-board/{}?includeCompensation=true"
DIRECTORY = "https://datahub.io/lastroundai-hiring-data/lastroundai-hiring-data/_r/-/ats-directory/lastroundai-ats-company-directory-2026-08.csv"
SLUG_RE = re.compile(r"(?:jobs\.ashbyhq\.com|api\.ashbyhq\.com/posting-api/job-board)/([A-Za-z0-9._%-]+)", re.I)
US_COUNTRIES = {"united states", "usa", "us", "united states of america"}


LAST = ROOT / "data" / "ashby_last.json"


def settings():
    import tomllib
    c = tomllib.loads((ROOT / "config.toml").read_text())
    return {"enabled": False, "active_days": 90, "recheck_days": 7, **c.get("sources", {}).get("ashby_list", {})}


def stale(st=None):
    """True when the list is missing or older than recheck_days."""
    st = st or settings()
    try:
        age = datetime.now(timezone.utc) - datetime.fromisoformat(load()["checked"])
        return age > timedelta(days=float(st["recheck_days"]))
    except (KeyError, TypeError, ValueError):
        return True


def load():
    try:
        return json.loads(LIST.read_text())
    except (OSError, ValueError):
        return {"checked": None, "companies": []}


def slugs():
    """The companies the search reads: every company on the list."""
    return [c["slug"] for c in load().get("companies", [])]


def _fetch(url, timeout=40):
    import fetch_jobs
    req = urllib.request.Request(url, headers={"User-Agent": fetch_jobs.UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout, context=fetch_jobs.SSL_CTX) as r:
        return r.read().decode("utf-8", errors="replace")


def is_us(j):
    """True when an Ashby job is in the U.S.: its address, one of its other locations, or its place name says so."""
    import fetch_jobs
    places = [j] + list(j.get("secondaryLocations") or [])
    for p in places:
        country = str(((p.get("address") or {}).get("postalAddress") or {}).get("addressCountry") or "").strip().lower()
        if country in US_COUNTRIES:
            return True
    for p in places:
        loc = str(p.get("location") or "")
        if fetch_jobs.US_RE.search(loc) and not (fetch_jobs.NON_US_RE.search(loc) and not fetch_jobs.US_STRONG_RE.search(loc)):
            return True
    return False


def candidates():
    """{slug: company name or ""} from every source listed in the module notes."""
    out = {}

    def add(s, name=""):
        s = urllib.parse.unquote(str(s)).strip().strip(".").lower()
        if s and s not in ("api", "embed", "posting-api") and not out.get(s):
            out[s] = name

    for c in load().get("companies", []):
        add(c["slug"], c.get("name", ""))
    try:
        for s in json.loads((ROOT / "data" / "boards.json").read_text()).get("ashby", {}):
            add(s)
    except (OSError, ValueError):
        pass
    import tomllib
    cfg = tomllib.loads((ROOT / "config.toml").read_text())
    for s in cfg.get("sources", {}).get("ashby", []) or []:
        add(s)
    for r in cfg.get("sources", {}).get("github", {}).get("repos", []):
        for br in [r.get("branch")] + ["dev", "main"]:
            try:
                raw = _fetch(f"https://raw.githubusercontent.com/{r['name']}/{br}/.github/scripts/listings.json", 90)
            except Exception:
                continue
            for m in SLUG_RE.finditer(raw):
                add(m.group(1))
            break
    co = Path(cfg.get("sources", {}).get("careerops", {}).get("root", "~/career-ops")).expanduser() / "portals.yml"
    if co.exists():
        for m in SLUG_RE.finditer(co.read_text()):
            add(m.group(1))
    try:
        for row in csv.DictReader(io.StringIO(_fetch(DIRECTORY, 90))):
            if row.get("ats_vendor", "").lower() == "ashby" and row.get("board_slug"):
                add(row["board_slug"], row.get("company_name", ""))
    except Exception as e:
        print(f"  (the LastRound directory didn't load: {e})")
    return out


def check(slug, name="", active_days=90):
    """One company's board: None when it's gone, else what it holds right now."""
    try:
        d = json.loads(_fetch(API.format(urllib.parse.quote(slug))))
    except Exception:
        return None
    import fetch_jobs
    now = datetime.now(timezone.utc)
    jobs = [j for j in d.get("jobs") or [] if j.get("isListed", True)]
    us = [j for j in jobs if is_us(j)]
    recent = [j for j in us if (fetch_jobs.to_dt(j.get("publishedAt")) or now - timedelta(days=999)) > now - timedelta(days=active_days)]
    early = [j for j in us if fetch_jobs.EARLY_RE.search(j.get("title") or "") and not fetch_jobs.SENIOR_RE.search(j.get("title") or "")]
    last = max((j.get("publishedAt") or "" for j in us), default="")
    return {"slug": slug, "name": name or slug, "jobs": len(jobs), "us_jobs": len(us), "us_recent": len(recent),
            "early_career": len(early), "with_pay": sum(1 for j in us if (j.get("compensation") or {}).get("compensationTierSummary")),
            "last_posted": last[:10]}


def build(workers=16):
    st = settings()
    cands = candidates()
    print(f"Checking {len(cands)} candidate companies on Ashby…")
    with ThreadPoolExecutor(workers) as ex:
        got = list(ex.map(lambda kv: check(kv[0], kv[1], st["active_days"]), cands.items()))
    alive = [g for g in got if g]
    keep = sorted((g for g in alive if g["us_recent"] > 0), key=lambda g: (-g["early_career"], -g["us_jobs"], g["slug"]))
    data = {"checked": datetime.now(timezone.utc).isoformat(timespec="seconds"), "candidates": len(cands),
            "boards_alive": len(alive), "active_days": st["active_days"], "companies": keep}
    LIST.write_text(json.dumps(data, indent=1) + "\n")
    print(f"{len(keep)} U.S. companies hiring now (of {len(alive)} live boards, {len(cands)} candidates). "
          f"{sum(g['us_jobs'] for g in keep)} U.S. jobs, {sum(g['early_career'] for g in keep)} early-career.")
    return data


def search():
    """Find jobs → Search the Ashby list: every company on it, through your usual checks, into your matches, rated."""
    import tomllib
    import fetch_jobs
    import progress
    import shortlist
    c, ls, st = tomllib.loads((ROOT / "config.toml").read_text()), shortlist.settings(), settings()
    started = datetime.now().astimezone().isoformat(timespec="minutes")
    progress.ensure_run("Ashby search")
    progress.stage("find", "running", "Searching the Ashby company list")
    errors = []
    if stale(st):
        progress.event("find", "Ashby: checking which companies are hiring in the U.S. now (a few minutes)")
        try:
            build()
        except Exception as e:
            errors.append(f"the list check failed: {e}")
    c = {**c, "sources": {**c.get("sources", {}), "ashby_list": {**c.get("sources", {}).get("ashby_list", {}), "enabled": True}}}
    new, skipped = fetch_jobs.main(c, pool=True, only={"ashby"})
    pool = shortlist.load()
    now = datetime.now().astimezone().isoformat(timespec="minutes")
    added = [j for j in new if j["id"] not in pool]
    for j in added:
        pool[j["id"]] = {**j, "added": now, "fit": None}
    shortlist.save(pool)
    shortlist.rate_unrated(pool, ls, c)
    summary = (f"Ashby: {len(added)} new job(s) from {len(slugs())} companies added to your matches"
               + (f", {len(skipped)} didn't pass your checks" if skipped else ""))
    LAST.parent.mkdir(exist_ok=True)
    LAST.write_text(json.dumps({"time": started, "added": len(added), "skipped": len(skipped), "summary": summary,
                                "errors": errors + [e for e in fetch_jobs.ERRORS if e.startswith("Ashby")][:5]}, indent=1))
    progress.event("find", summary, level="ok" if added else "info")
    progress.stage("find", "done", summary)
    progress.current()
    return summary


def status():
    """For the Find jobs tab: the list, when it was checked, and the last search."""
    d, st = load(), settings()
    try:
        last = json.loads(LAST.read_text())
    except (OSError, ValueError):
        last = None
    cs = d.get("companies", [])
    return {"enabled": bool(st["enabled"]), "companies": len(cs), "checked": d.get("checked"), "boards_alive": d.get("boards_alive"),
            "us_jobs": sum(c["us_jobs"] for c in cs), "early_career": sum(c["early_career"] for c in cs),
            "with_pay": sum(c["with_pay"] for c in cs), "last": last,
            "top": [{"name": c["name"], "slug": c["slug"], "early_career": c["early_career"], "us_jobs": c["us_jobs"]} for c in cs[:12]]}


def stats():
    d = load()
    cs = d.get("companies", [])
    print(f"{len(cs)} companies, checked {d.get('checked')}: {sum(c['us_jobs'] for c in cs)} U.S. jobs, "
          f"{sum(c['early_career'] for c in cs)} early-career, {sum(c['with_pay'] for c in cs)} with pay listed")
    for c in cs[:15]:
        print(f"  {c['name'][:28]:28} {c['us_jobs']:5} U.S. jobs, {c['early_career']:3} early-career  last {c['last_posted']}")


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    if "--stats" in sys.argv:
        stats()
    elif "--search" in sys.argv:
        print(search())
    else:
        build()
