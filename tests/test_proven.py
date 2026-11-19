import os
JH = os.environ.get("JH_TEST_DIR", os.getcwd())
os.chdir(JH)
import sys, json
sys.path.insert(0, JH)
from datetime import datetime, timedelta, timezone
from pathlib import Path
import ledger
import shortlist
import import_jobs
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)
now = datetime.now(timezone.utc)

ok(ledger.ats_of("https://job-boards.greenhouse.io/wing/jobs/1") == "greenhouse" and ledger.ats_of("https://jobs.ashbyhq.com/x/1") == "ashbyhq"
   and ledger.ats_of("https://go.vansh.nyc/e3") == "", "the application site is read from the link (a short link: unknown)")

# the record: Greenhouse sent by itself twice (one through a GitHub-list short link), Lever only by you
f = Path("applications/short"); f.mkdir(parents=True, exist_ok=True)
(f / "job.json").write_text(json.dumps({"url": "https://go.vansh.nyc/e3", "apply_url": "https://boards.greenhouse.io/beli/jobs/9"}))
entries = [{"by": "auto", "url": "https://job-boards.greenhouse.io/a/jobs/1", "folder": "nope"},
           {"by": "auto", "url": "https://go.vansh.nyc/e3", "folder": "short"},
           {"by": "you", "url": "https://jobs.lever.co/c/1", "folder": "nope"}]
sites = ledger.proven_sites(entries)
ok(sites == {"greenhouse": 2}, f"sites where it sent applications by itself: only those count, short links by where they led ({sites})")

# the top list: a job on a proven site goes before a better fit elsewhere
ledger._save([{**e, "key": f"k{i}", "company": f"C{i}", "title": "T", "applied_at": (now - timedelta(days=2)).isoformat()}
              for i, e in enumerate(entries)])
posted = (now - timedelta(hours=5)).isoformat()
pool = {"a": {"id": "a", "title": "SWE Intern", "company": "Lev", "url": "https://jobs.lever.co/lev/1", "fit": 9, "posted": posted},
        "b": {"id": "b", "title": "SWE Intern", "company": "Gh", "url": "https://job-boards.greenhouse.io/gh/jobs/2", "fit": 7, "posted": posted}}
st = shortlist.settings()
ok([e["id"] for e in shortlist.top(pool, st)] == ["b", "a"], "top list: the Greenhouse job (it has worked there) goes before a better fit on Lever")
ok([e["id"] for e in shortlist.top(pool, {**st, "proven_first": False})] == ["a", "b"], "...with proven_sites_first off: by fit as before")

# "apply to 5" counts only applications sent with no help from you
t0 = now - timedelta(minutes=1)
ledger._save([{"key": "x1", "company": "A", "title": "T", "by": "auto", "applied_at": now.isoformat()},
              {"key": "x2", "company": "B", "title": "T", "by": "you", "applied_at": now.isoformat()},
              {"key": "x3", "company": "C", "title": "T", "by": "auto", "applied_at": (now - timedelta(hours=3)).isoformat()}])
ok(shortlist.sent_since(t0) == 2 and shortlist.sent_since(t0, auto_only=True) == 1, "sent since the run began: 2, of which 1 by itself")
for name, by in (("by_auto", "auto"), ("by_you", "you")):
    d = Path("applications", name); d.mkdir(exist_ok=True); (d / "submitted_by.txt").write_text(by)
ok(import_jobs.by_auto(Path("applications/by_auto")) and not import_jobs.by_auto(Path("applications/by_you")),
   "a request's goal counts the ones Job Hunter sent, not the ones you finished")
