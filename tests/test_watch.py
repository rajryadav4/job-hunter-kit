import os
JH = os.environ.get("JH_TEST_DIR", os.getcwd())
if "jh-test-" not in JH:  # it writes data/: only ever inside run_all.py's temporary copy of the project
    raise SystemExit("Run the tests with: python tests/run_all.py")
os.chdir(JH)
import hashlib, json, subprocess, sys, tempfile, tomllib, urllib.error
from datetime import datetime, timedelta
from pathlib import Path
sys.path.insert(0, JH)
import approval
import assistant
import fetch_jobs as F
import notify
import progress
import shortlist as SL
import tailor
import watch as W
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)
hours = lambda h: (F.NOW - timedelta(hours=h))
cfg = tomllib.loads(Path("config.toml").read_text())


def J(co, title="Software Engineer Intern", posted_h=2, url=None):
    return F.job("GitHub SimplifyJobs", co, title, "Seattle, WA", url or f"https://job-boards.greenhouse.io/{co.lower()}/jobs/1",
                 hours(posted_h), "Python SQL React AWS. CPT welcome. " * 12)


# ---- the fast search: only the quick sources, only postings never seen before
known, fresh = J("Known"), J("Brandnew")
calls = []
F.SOURCES = [("github", lambda c, s: (calls.append("github"), [dict(known), dict(fresh)])[1]),
             ("remoteok", lambda c, s: (calls.append("remoteok"), [J("Slowboard")])[1])]
Path("data/first_seen.json").write_text(json.dumps({hashlib.sha1(known["url"].lower().encode()).hexdigest(): hours(30).isoformat()}))
progress.end_run("ok")
before = json.loads(Path("data/run.json").read_text()) if Path("data/run.json").exists() else {}
new, _ = F.main(cfg, pool=True, fast=True)
ok(calls == ["github"], f"the hourly check reads only the quick sources ({calls})")
ok([j["company"] for j in new] == ["Brandnew"], f"...and only postings never seen before ({[j['company'] for j in new]})")
ok(not Path("data/screened.json").exists() and not list(Path("reports").glob("jobs_*.md")),
   "no report and no screened list from an hourly check")
after = json.loads(Path("data/run.json").read_text()) if Path("data/run.json").exists() else {}
ok(after.get("id") == before.get("id"), "it doesn't start a run on the dashboard")
calls.clear()
new2, _ = F.main(cfg, pool=True, fast=True)
ok(new2 == [], "the same posting an hour later isn't new any more")

# ---- a job the older, stricter screen marked "seen" (Microsoft's Eightfold site needs an account) comes back
old = J("Microsoft", "Software Engineer Intern - CoreAI", url="https://apply.careers.microsoft.com/careers/job/1970393557114913")
F.SOURCES = [("github", lambda c, s: [dict(old)])]
oid = hashlib.sha1(old["url"].lower().encode()).hexdigest()
Path("data/seen.json").write_text(json.dumps({oid: hours(5).isoformat(), F.same_job_key(old): hours(5).isoformat()}))
got_off, _ = F.main({**cfg, "browse": {**cfg.get("browse", {}), "collect_all": False}}, pool=True)
ok(not any(j["id"] == oid for j in got_off), "without collect_all a 'seen' job stays hidden")
got_on, _ = F.main({**cfg, "browse": {**cfg.get("browse", {}), "collect_all": True}}, pool=True)
ok(any(j["id"] == oid for j in got_on),
   "with collect_all a job an older screen marked 'seen' is found again (the top list remembers jobs, not seen.json)")
F.COLLECT.update(all=False)

# ---- is the posting still open? (checked before any resume is tailored)
os.environ.pop("JH_NO_NETWORK", None)
real_json, real_html = F.get_json, F._get_html
def gone(url):
    raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
F.get_json = gone
ok(F.posting_closed({"url": "https://job-boards.greenhouse.io/acme/jobs/123456"}), "Greenhouse says 404: closed")
F.get_json = lambda url: {"id": 1}
ok(not F.posting_closed({"url": "https://job-boards.greenhouse.io/acme/jobs/123456"}), "Greenhouse still has it: open")
F.get_json = lambda url: {"jobs": [{"jobUrl": "https://jobs.ashbyhq.com/acme/11111111-2222-3333-4444-555555555555"}]}
ok(not F.posting_closed({"url": "https://jobs.ashbyhq.com/acme/11111111-2222-3333-4444-555555555555"}), "on the Ashby board: open")
ok(F.posting_closed({"url": "https://jobs.ashbyhq.com/acme/99999999-2222-3333-4444-555555555555"}), "gone from the Ashby board: closed")
F._get_html = lambda url: "<h1>Sorry, this position is no longer accepting applications</h1>"
ok(F.posting_closed({"url": "https://careers.example.com/jobs/7"}), "a page that says it's no longer accepting applications: closed")
F._get_html = lambda url: "<h1>Software Engineer Intern</h1><p>Apply now</p>"
ok(not F.posting_closed({"url": "https://careers.example.com/jobs/7"}), "a page with the posting: open")
def boom(url):
    raise TimeoutError("slow")
F._get_html = boom
ok(not F.posting_closed({"url": "https://careers.example.com/jobs/7"}), "can't tell (no answer): treated as open")
F.get_json, F._get_html = real_json, real_html
os.environ["JH_NO_NETWORK"] = "1"
ok(not F.posting_closed({"url": "https://job-boards.greenhouse.io/acme/jobs/123456"}), "tests and offline: never a request")

# a closed posting costs no Claude run
home = tempfile.mkdtemp()
skill = cfg["profile"].get("tailor_skill", "jd-resume-tailor")
(Path(home) / ".claude" / "skills" / skill).mkdir(parents=True)
(Path(home) / ".claude" / "skills" / skill / "SKILL.md").write_text("x")
old_home, os.environ["HOME"] = os.environ.get("HOME", ""), home
os.environ.pop("JH_NO_CLAUDE", None)
real_which, real_closed, real_run = tailor.shutil.which, F.posting_closed, tailor.run_claude
tailor.shutil.which = lambda x: "/usr/bin/true"
F.posting_closed = lambda j: True
ran = []
tailor.run_claude = lambda *a, **k: ran.append(1) or ""
closed_job = {**J("Closedco"), "id": "c" * 40}
got = tailor.main(jobs=[closed_job])
f = tailor.folder_for(closed_job)
ok(got == [] and not ran and json.loads((f / "manifest.json").read_text()).get("eligibility") == "blocked"
   and (f / "skipped.flag").exists(), "a closed posting is skipped before Claude is called (no tokens)")
tailor.shutil.which, F.posting_closed, tailor.run_claude = real_which, real_closed, real_run
os.environ["HOME"], os.environ["JH_NO_CLAUDE"] = old_home, "1"

# ---- held for your OK: shown in the approval table even in auto mode, never sent by itself
def ready(name, held=False):
    f = Path("applications") / name
    f.mkdir(parents=True, exist_ok=True)
    (f / "manifest.json").write_text(json.dumps({"eligibility": "ok", "fit": 8}))
    (f / "job.json").write_text(json.dumps({"title": "Data Intern", "company": name, "url": f"https://x.example/{name}"}))
    if held:
        approval.hold(f)
    return f


plain, held = ready("plainco"), ready("heldco", held=True)
rows = approval.waiting()
ok(not approval.batch() and [r["folder"] for r in rows] == ["heldco"] and rows[0]["new"],
   "auto mode: only the new internship held for you waits in the approval table, marked New")
ok(approval.is_held(held) and not approval.is_held(plain), "held until you approve it")
kept = approval.unheld(sorted(Path("applications").glob("*")))
ok(held not in kept and plain in kept, "the unattended applying leaves a held one alone")
src = Path("auto_apply.py").read_text()
ok("folders = approval.unheld(folders)" in src, "...the same filter auto_apply's unattended run uses")
approval.approve(["heldco"])
ok(not approval.is_held(held) and "heldco" in [f.name for f in approval.approved()], "your Approve tap releases it to be sent")
ok([f.name for f in approval.to_send()] == ["heldco"], "an approved one not yet sent is due for the apply queue")
items = approval.queue_items(approval.to_send())
ok(items == [{"url": "https://x.example/heldco", "title": "Data Intern", "company": "heldco"}] and approval.to_send() == [],
   "it goes to the apply queue once, with its link (the resume already made is reused)")
import dashboard as _d, inspect as _i
src = _i.getsource(_d.H.do_POST)
ok('if body.get("now") or not approval.batch():' in src and "send_approved()" in src and "start_task(\"approved\")" not in src,
   "Apply / OK on the table sends through the apply queue at once: never lost when something else is running")
ok("approval.to_send()" in _i.getsource(_d.queue_loop), "anything you OK'd earlier and that wasn't sent is queued by itself")

# ---- one check, end to end (mocked: no network, no Claude, no phone)
for p in ("data/pool.json", "data/shortlist.json"):
    Path(p).unlink(missing_ok=True)
NEW = [{**J("Hotco", posted_h=1), "id": "h" * 40}, {**J("Okayco", "Data Engineer Intern", posted_h=3), "id": "o" * 40},
       {**J("Oldco", "Cloud Intern", posted_h=24 * 6), "id": "d" * 40}]
F.main = lambda c=None, pool=False, fast=False: ([dict(x) for x in NEW], [])
assistant.backend = lambda: "api"
W.assistant = assistant
rated = []
SL.rate = lambda jobs, st, c, detail=None: rated.append([j["company"] for j in jobs]) or {
    j["id"]: ({"Hotco": 9.0, "Okayco": 5.0}.get(j["company"], 7.0), "why") for j in jobs}
tailored = []
def fake_tailor(jobs=None, model=None):
    f = ready(jobs[0]["company"].lower() + "_new")
    tailored.append(jobs[0]["company"])
    return [f]
tailor.main = fake_tailor
sent = []
notify.send = lambda title, text, path=None, priority=3, phone_too=True, **kw: sent.append((title, text, path))
W.notify = notify
c2 = {**cfg, "watch": {"on_new": "prepare"}}
out = W.check(c2)
pool = SL.load()
ok(out["new"] == 3 and rated == [["Hotco", "Okayco"]], f"only the ones posted in the last 2 days are rated ({rated})")
ok(tailored == ["Hotco"] and (Path("applications") / "hotco_new" / "hold.flag").exists(),
   "Prepare: the good fit's resume is ready and held for your Approve")
ok(pool["h" * 40].get("held") == "prepare" and not any(e["id"] == "h" * 40 for e in SL.top()),
   "...and it stays off the top list, so no apply time sends it")
ok(pool["d" * 40]["fit"] is None, "an older posting seen for the first time joins the pool for the daily rating")
ok(len(sent) == 1 and "Hotco" in sent[0][1] and "9/10" in sent[0][1] and "Resume ready for 1" in sent[0][1] and sent[0][2] == "/#new",
   f"one phone alert, for the good fit, saying its resume is ready ({sent})")
key = os.environ.get("JH_DASHBOARD_KEY", "")
ok(all("key=" not in t and (not key or key not in t) for _, t, _ in sent), "the alert carries no dashboard key")
ok(json.loads(Path("data/watch.json").read_text())["ready"] == ["Software Engineer Intern @ Hotco"], "the dashboard sees the last check")

# "list": it joins the top list instead
NEW = [{**J("Listco", posted_h=1), "id": "l" * 40}]
SL.rate = lambda jobs, st, c, detail=None: {j["id"]: (8.5, "why") for j in jobs}
tailored.clear(); sent.clear()
W.check({**cfg, "watch": {"on_new": "list"}})
ok(any(e["id"] == "l" * 40 for e in SL.top()) and not tailored and sent and sent[0][2] == "/#new",
   "Add to list: on the top list for the next apply time, nothing tailored now")

# nothing new: no Claude call at all
NEW, rated = [], []
SL.rate = lambda jobs, st, c, detail=None: rated.append(1) or {}
sent.clear()
W.check(c2)
ok(not rated, "nothing new: no Claude tokens spent")
ok(not sent, "nothing new: no alert")

# while the daily search runs, a check waits for the next hour
progress.start_run("top list")
progress.stage("find", "running")
ok(W.check(c2) == {"skipped": "search running"}, "a check skips its turn while the daily search is running")
progress.end_run("ok")

# ---- on / off (a temporary folder, never your real launchd)
agents = Path(tempfile.mkdtemp())
W.AGENTS = agents
lc = []
W._launchctl = lambda *a: lc.append(a) or subprocess.CompletedProcess(a, 0, "", "")
msg = W.install()
p = agents / f"{W.AGENT}.plist"
t = p.read_text()
ok(p.exists() and "<integer>3600</integer>" in t and "run_list.sh</string><string>watch" in t and W.installed(),
   f"turned on: every 60 minutes through run_list.sh ({msg})")
ok(W.status()["on"] and W.status()["on_new"] in W.MODES, "status for the dashboard")
W.remove()
ok(not p.exists() and not W.installed(), "turned off: the schedule is gone")
ok(all("gui/" in " ".join(map(str, a)) for a in lc), "launchctl only through the (mocked) helper")
