"""career-ops (github.com/career-ops-hq/career-ops) as one more job source.

career-ops' scanners search company job boards (its own list of companies, or every company on Greenhouse, Lever and
Ashby) and write what they find to its data/pipeline.md. Job Hunter reads that file like any other source, so each
job gets the same checks (internship, U.S., age, eligibility, never twice), the same rating and the same apply queue.

    python careerops.py --search                 search career-ops' own list of companies, then add what it found
    python careerops.py --search --everywhere    also search every company on [sources.careerops] ats (slow)
    python careerops.py --search --days 3        ...posted in the last 3 days (--everywhere only; default 7)
    python careerops.py --status                 is career-ops installed, and what did the last search find

config.toml:
    [sources.careerops]
    enabled = true             # every top-list refresh also reads what career-ops found
    root = "~/career-ops"      # where career-ops is installed (JH_CAREEROPS_ROOT overrides it)
    ats = "greenhouse,lever,ashby"
"""
import csv
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LAST = ROOT / "data" / "careerops.json"  # what the last search found, for the Find jobs tab
SOURCE = "career-ops"
LABELS = re.compile(r"^(posted|trust|yrs|note|rank|via|comp):\s*", re.I)
SEARCH_TIMEOUT = {"tracked": 20 * 60, "everywhere": 45 * 60}


def cfg():
    return tomllib.loads((ROOT / "config.toml").read_text())


def settings(c=None, section=None):
    """[sources.careerops] with defaults, from the whole config (c) or from that section itself."""
    sec = section if section is not None else (c if c is not None else cfg()).get("sources", {}).get("careerops", {})
    sec = sec if isinstance(sec, dict) else {}
    root = os.environ.get("JH_CAREEROPS_ROOT") or sec.get("root") or "~/career-ops"
    return {"enabled": bool(sec) and sec.get("enabled", True) is not False,
            "root": Path(root).expanduser(), "ats": str(sec.get("ats", "greenhouse,lever,ashby"))}


def node():
    """The node program, or None. The dashboard runs with a short PATH, so the usual install places are checked too."""
    for p in (shutil.which("node"), "/opt/homebrew/bin/node", "/usr/local/bin/node"):
        if p and Path(p).exists():
            return p
    return None


def installed(root):
    return (Path(root) / "scan.mjs").exists()


# ------------------------------------------------------------------------------------------------ reading

def parse_line(line):
    """One pipeline.md line -> {url, company, title, location, posted} or None.
    `- [ ] {url} | {company} | {title}[ | {location}[ | {comp}]][ | posted: YYYY-MM-DD][ | note: ...]`"""
    m = re.match(r"^\s*-\s*\[ \]\s*(.+)$", line)
    if not m:
        return None
    cells = [x.strip() for x in m.group(1).split(" | ")]
    url = cells[0]
    if not re.match(r"^https?://", url) or len(cells) < 3:
        return None
    out = {"url": url, "company": cells[1], "title": cells[2], "location": "", "posted": None}
    plain = []
    for cell in cells[3:]:
        lab = LABELS.match(cell)
        if lab and lab.group(1).lower() == "posted":
            d = cell[lab.end():].strip()
            if re.match(r"^\d{4}-\d{2}-\d{2}$", d):
                out["posted"] = d
        elif not lab:
            plain.append(cell)
    if plain:
        out["location"] = plain[0]
    return out


def pending(root):
    """The jobs under '## Pending' in career-ops' data/pipeline.md (not the ones it already processed)."""
    p = Path(root) / "data" / "pipeline.md"
    if not p.exists():
        return []
    out, inside = [], False
    for line in p.read_text(errors="replace").splitlines():
        if line.startswith("## "):
            inside = line.strip().lower() == "## pending"
            continue
        if inside and (row := parse_line(line)):
            out.append(row)
    return out


def first_seen(root):
    """url -> the day career-ops first saw it (data/scan-history.tsv), for jobs without a posting date."""
    p = Path(root) / "data" / "scan-history.tsv"
    if not p.exists():
        return {}
    seen = {}
    with p.open(newline="", errors="replace") as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            if r.get("url") and r.get("first_seen"):
                seen.setdefault(r["url"].strip(), r["first_seen"].strip()[:10])
    return seen


def _day(day):
    """'2026-12-04' -> that day at midnight UTC (a datetime, as fetch_jobs.job wants), else None."""
    try:
        return datetime.fromisoformat(f"{day}T00:00:00+00:00") if day and re.match(r"^\d{4}-\d{2}-\d{2}$", day) else None
    except ValueError:
        return None


def src(c0, s):
    """fetch_jobs source: what career-ops found and Job Hunter doesn't have in its pool yet."""
    import fetch_jobs
    import hashlib
    import shortlist
    st = settings(section=c0 if isinstance(c0, dict) else {})
    if not installed(st["root"]):
        return []
    known = set(shortlist.load())
    dates = first_seen(st["root"])
    out = []
    for r in pending(st["root"]):
        if hashlib.sha1(r["url"].strip().lower().encode()).hexdigest() in known:
            continue  # already in your matches: no need to read its posting again
        posted = _day(r["posted"]) or _day(dates.get(r["url"]))
        j = fetch_jobs.job(SOURCE, r["company"], r["title"], r["location"], r["url"], posted=posted)
        j["posted_day_only"] = True  # career-ops gives a day, not a time: "new in the last hours" counts from when it was found
        out.append(j)
    return out


def hourly(c=None):
    """The hourly new-job check (watch.py): search career-ops' company list, and every company on [sources.careerops]
    ats once every everywhere_every_hours (24 by default: some 15,000 boards, too many to ask every hour). What it finds
    lands in career-ops' pipeline, which the same check reads next. Returns what it did, or None when it's off."""
    c = c if c is not None else cfg()
    sec = c.get("sources", {}).get("careerops")
    if not isinstance(sec, dict) or sec.get("enabled") is False or sec.get("hourly", True) is False:
        return None
    st = settings(c)
    if not installed(st["root"]):
        return None
    try:
        state = json.loads(LAST.read_text())
    except Exception:
        state = {}
    every = float(sec.get("everywhere_every_hours", 24))
    last = state.get("last_everywhere")
    due = every > 0 and (not last or (datetime.now().astimezone() - datetime.fromisoformat(last)).total_seconds() >= every * 3600)
    r = scan(st, everywhere=due, days=1, quiet=True)
    now = datetime.now().astimezone().isoformat(timespec="minutes")
    state["last_hourly"] = now
    if due and not any(e.startswith("every company") for e in r["errors"]):
        state["last_everywhere"] = now
    LAST.parent.mkdir(exist_ok=True)
    LAST.write_text(json.dumps(state, indent=1))
    return {**r, "everywhere": due}


# ------------------------------------------------------------------------------------------------ searching

def _run(cmd, root, timeout):
    """Run one career-ops scanner; returns (its JSON on stdout or {}, error text or "")."""
    try:
        r = subprocess.run(cmd, cwd=root, capture_output=True, text=True, timeout=timeout,
                           env={**os.environ, "NO_COLOR": "1"})
    except subprocess.TimeoutExpired:
        return {}, f"stopped after {timeout // 60} minutes"
    except OSError as e:
        return {}, str(e)
    try:
        data = json.loads(r.stdout) if r.stdout.strip() else {}
    except json.JSONDecodeError:
        data = {}
    err = "" if r.returncode in (0, 2) else (r.stderr.strip().splitlines() or [f"exit {r.returncode}"])[-1][:300]
    return data, err


def scan(st, everywhere=False, days=7, quiet=False):
    """Ask career-ops to search; it appends new jobs to its data/pipeline.md. Returns what each scanner reported.
    quiet: the hourly check (watch.py): nothing on the dashboard's live run."""
    out = {"errors": []}
    if quiet:
        class _Q:
            def __getattr__(self, name):
                return lambda *a, **k: None
        progress = _Q()
    else:
        import progress
    if os.environ.get("JH_NO_NETWORK") == "1":  # tests: never a real search
        out["errors"].append("searching is off (tests)")
        return out
    exe = node()
    if not exe:
        out["errors"].append("Node.js isn't installed (career-ops needs it): brew install node")
        return out
    root = st["root"]
    progress.current(step="career-ops: searching its list of companies")
    progress.event("find", "career-ops: searching its list of companies")
    data, err = _run([exe, "scan.mjs", "--json", "--quiet"], root, SEARCH_TIMEOUT["tracked"])
    out["tracked"] = {k: data.get(k) for k in ("scanned", "found", "filtered", "duplicates", "added")}
    if err:
        out["errors"].append(f"company list: {err}")
    else:
        progress.event("find", f"career-ops: {data.get('added', 0)} new job(s) from {data.get('scanned', 0)} company boards")
    if everywhere:
        progress.current(step=f"career-ops: searching every company on {st['ats']} (this takes a while)")
        progress.event("find", f"career-ops: searching every company on {st['ats']}, posted in the last {days} day(s)")
        data, err = _run([exe, "scan-ats-full.mjs", "--json", "--since", str(days), "--ats", st["ats"]], root,
                         SEARCH_TIMEOUT["everywhere"])
        out["everywhere"] = {"companies": data.get("companiesScanned"), "kept": len(data.get("offers") or [])}
        if err:
            out["errors"].append(f"every company: {err}")
        else:
            progress.event("find", f"career-ops: {out['everywhere']['kept']} matching job(s) across "
                                   f"{out['everywhere']['companies'] or 0} companies")
    return out


def search(everywhere=False, days=7):
    """Search with career-ops, put its internships through Job Hunter's checks, add them to your matches and rate them."""
    import fetch_jobs
    import progress
    import shortlist
    c, ls = cfg(), shortlist.settings()
    st = settings(c)
    started = datetime.now().astimezone().isoformat(timespec="minutes")
    result = {"time": started, "everywhere": everywhere, "days": days, "added": 0, "skipped": 0, "errors": []}
    try:
        old = json.loads(LAST.read_text())
        result.update({k: old[k] for k in ("last_everywhere", "last_hourly") if k in old})
    except Exception:
        pass
    progress.ensure_run("career-ops search")
    progress.stage("find", "running", "Searching with career-ops")
    if not installed(st["root"]):
        result["errors"].append(f"career-ops isn't installed at {st['root']} ([sources.careerops] root in config.toml)")
    else:
        result.update(scan(st, everywhere, days))
        if everywhere and not any(e.startswith("every company") for e in result["errors"]):
            result["last_everywhere"] = started
        c = {**c, "sources": {**c.get("sources", {}), "careerops": {**c.get("sources", {}).get("careerops", {}),
                                                                  "enabled": True}}}
        new, skipped = fetch_jobs.main(c, pool=True, only={"careerops"})
        pool = shortlist.load()
        now = datetime.now().astimezone().isoformat(timespec="minutes")
        added = [j for j in new if j["id"] not in pool]
        for j in added:
            pool[j["id"]] = {**j, "added": now, "fit": None}
        shortlist.save(pool)
        shortlist.rate_unrated(pool, ls, c)
        result.update(added=len(added), skipped=len(skipped),
                      found=[{"id": j["id"], "title": j["title"], "company": j["company"]} for j in added][:50],
                      not_eligible=[{"title": j["title"], "company": j["company"], "url": j["url"],
                                     "why": j.get("skip_reason") or j.get("skip_category") or ""} for j in skipped][:50])
        for j in skipped[:20]:
            progress.event("find", f"career-ops: skipped {j['title']} at {j['company']}: "
                                   f"{j.get('skip_reason') or j.get('skip_category')}", level="info")
    summary = (f"career-ops: {result['added']} new internship(s) added to your matches"
               + (f", {result['skipped']} didn't pass your checks" if result["skipped"] else ""))
    result["summary"] = summary
    LAST.parent.mkdir(exist_ok=True)
    LAST.write_text(json.dumps(result, indent=1))
    progress.event("find", summary, level="ok" if result["added"] else "info")
    for e in result["errors"]:
        progress.event("find", f"career-ops: {e}", level="warn")
    progress.stage("find", "done", summary)
    progress.current()
    return result


H1B_CACHE = ROOT / "data" / "h1b.json"


def h1b(company, c=None):
    """The employer's U.S. H-1B filing history (Department of Labor public data) from career-ops' h1b-sponsor plugin,
    looked up on this computer from its local index (nothing is sent anywhere). Returns
    {"status": "ok", "tier", "lca", "certified", "perm", "first_year", "last_year", "name"} or {"status": "off", "why"}.
    Answers are kept in data/h1b.json for 30 days."""
    st = settings(c)
    plugin = st["root"] / "plugins" / "h1b-sponsor" / "check.mjs"
    if not installed(st["root"]) or not plugin.exists():
        return {"status": "off", "why": "career-ops isn't installed"}
    if not (st["root"] / "data" / "h1b").is_dir() and not os.environ.get("H1B_INDEX_PATH"):
        return {"status": "off", "why": "the H-1B data isn't downloaded yet (career-ops: node plugins/h1b-sponsor/install-h1b-index.mjs)"}
    key = re.sub(r"\s+", " ", (company or "").strip().lower())
    if not key:
        return {"status": "off", "why": "no company name"}
    try:
        cache = json.loads(H1B_CACHE.read_text())
    except Exception:
        cache = {}
    hit = cache.get(key)
    if hit and (datetime.now().astimezone() - datetime.fromisoformat(hit["at"])).days < 30:
        return hit["answer"]
    exe = node()
    if not exe or os.environ.get("JH_NO_NETWORK") == "1":
        return {"status": "off", "why": "Node.js isn't installed" if not exe else "off in tests"}
    try:
        r = subprocess.run([exe, str(plugin), company.strip(), "--json"], cwd=st["root"], capture_output=True, text=True, timeout=30)
        d = json.loads(r.stdout)
    except Exception as e:
        return {"status": "off", "why": f"the lookup failed ({str(e)[:80]})"}
    if d.get("error") and not d.get("found"):
        return {"status": "off", "why": d["error"][:200]}
    t = d.get("totals") or {}
    answer = {"status": "ok", "tier": d.get("friendlinessTier") or "unknown", "found": bool(d.get("found")),
              "name": d.get("displayName") or company, "lca": t.get("n_lca") or 0, "certified": t.get("n_certified"),
              "perm": t.get("n_perm") or 0, "first_year": t.get("first_year"), "last_year": t.get("last_year")}
    cache[key] = {"at": datetime.now().astimezone().isoformat(timespec="seconds"), "answer": answer}
    H1B_CACHE.parent.mkdir(exist_ok=True)
    H1B_CACHE.write_text(json.dumps(cache, indent=1))
    return answer


def status(c=None):
    """For the Find jobs tab: is career-ops there, what's waiting in it, and what the last search found."""
    st = settings(c)
    try:
        last = json.loads(LAST.read_text())
    except Exception:
        last = None
    have = installed(st["root"])
    return {"enabled": st["enabled"], "installed": have, "root": str(st["root"]), "node": bool(node()),
            "ats": st["ats"], "pending": len(pending(st["root"])) if have else 0, "last": last}


def main(argv):
    if "--status" in argv:
        print(json.dumps(status(), indent=1))
        return 0
    if "--search" in argv:
        days = 7
        if "--days" in argv:
            try:
                days = max(1, min(30, int(argv[argv.index("--days") + 1])))
            except (IndexError, ValueError):
                print("--days needs a number from 1 to 30")
                return 2
        r = search("--everywhere" in argv, days)
        print(r["summary"])
        for e in r["errors"]:
            print("  !", e)
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
