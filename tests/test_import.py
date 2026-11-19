import os
JH = os.environ.get("JH_TEST_DIR", os.getcwd())
os.chdir(JH)
import sys, io, json, threading, time, tomllib, zipfile, http.client
sys.path.insert(0, JH)
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
import import_jobs as I
import fetch_jobs as F
import auto_apply as AA
import ledger
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)
fresh = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
old = (datetime.now(timezone.utc) - timedelta(days=20)).isoformat()

# ---- reading one job (no network: the APIs and pages are stand-ins)
API = {"https://boards-api.greenhouse.io/v1/boards/acme/jobs/123": {
    "title": "Software Engineer Intern", "company_name": "Acme", "location": {"name": "Seattle, WA"},
    "content": "&lt;p&gt;Python, SQL. CPT students welcome.&lt;/p&gt;", "absolute_url": "https://job-boards.greenhouse.io/acme/jobs/123",
    "first_published": fresh}}
PAGES = {
 "https://careers.example.com/jobs/9": """<html><head><title>Data Intern</title>
   <script type="application/ld+json">{"@context":"https://schema.org","@graph":[{"@type":"JobPosting","title":"Data Engineering Intern",
   "hiringOrganization":{"@type":"Organization","name":"Example Co"},"datePosted":"%s",
   "jobLocation":{"@type":"Place","address":{"addressLocality":"Boston","addressRegion":"MA","addressCountry":"US"}},
   "description":"<p>Build ETL pipelines in Python.</p>"}]}</script></head></html>""" % fresh[:10],
 "https://www.northwind.com/careers/swe": '<html><body>Apply here: <a href="https://boards.greenhouse.io/acme/jobs/123">Apply</a></body></html>',
}
F.get_json = lambda url: API[url]
I.fetch_text = lambda url: PAGES[url]

j = I.resolve("https://job-boards.greenhouse.io/acme/jobs/123")
ok(j and j["title"] == "Software Engineer Intern" and j["company"] == "Acme" and j["location"] == "Seattle, WA"
   and "CPT students welcome" in j["description"], "Greenhouse link read from its API")
j = I.resolve("https://careers.example.com/jobs/9")
ok(j and j["title"] == "Data Engineering Intern" and j["company"] == "Example Co" and j["location"] == "Boston, MA, US"
   and j["posted"], "company page read from its schema.org JobPosting data")
j = I.resolve("https://www.northwind.com/careers/swe")
ok(j and j["source"] == "Greenhouse" and j["title"] == "Software Engineer Intern", "careers page with an embedded Greenhouse posting")
ok(I.resolve("https://nothing.example.com/x") is None, "a link that can't be read: reported, not guessed")
j = I.resolve("https://nothing.example.com/y", {"title": "ML Intern", "company": "Zed", "location": "Austin, TX"})
ok(j and j["title"] == "ML Intern" and j["company"] == "Zed", "unreadable link from a spreadsheet: the row's own details are used")
API["https://boards-api.greenhouse.io/v1/boards/wing/jobs/8872471002"] = {
    "title": "Data Infra Software Engineering Intern, Summer 2027", "company_name": "Wing", "location": {"name": "Palo Alto, California"},
    "content": "Python, SQL.", "absolute_url": "https://wing.com/careers/8872471002?gh_jid=8872471002", "first_published": fresh}
j = I.resolve("https://wing.com/careers/8872471002?gh_jid=8872471002")  # wing.com itself only draws in a browser (404 here)
ok(j and j["source"] == "Greenhouse" and j["company"] == "Wing" and j["apply_url"] == "https://job-boards.greenhouse.io/wing/jobs/8872471002",
   "a careers page with ?gh_jid= read from Greenhouse under the site's board name")
ok(I.resolve("https://nothing.example.com/careers?gh_jid=55555555") is None, "a gh_jid no board knows: reported, not guessed")

# ---- spreadsheets
def xlsx(rows, links):
    """A minimal .xlsx: strings inline, hyperlinks on some cells (the way Excel stores 'Apply' links)."""
    cell = lambda ref, v: f'<c r="{ref}" t="inlineStr"><is><t>{v}</t></is></c>'
    body = "".join(f'<row r="{i+1}">' + "".join(cell(f"{'ABCD'[k]}{i+1}", v) for k, v in enumerate(r)) + "</row>" for i, r in enumerate(rows))
    hl = "".join(f'<hyperlink ref="{ref}" r:id="rId{n}"/>' for n, ref in enumerate(links, 1))
    sheet = ('<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
             'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
             f"<sheetData>{body}</sheetData><hyperlinks>{hl}</hyperlinks></worksheet>")
    rels = ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + "".join(f'<Relationship Id="rId{n}" Target="{u}" TargetMode="External"/>' for n, u in enumerate(links.values(), 1))
            + "</Relationships>")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("xl/worksheets/sheet1.xml", sheet)
        z.writestr("xl/worksheets/_rels/sheet1.xml.rels", rels)
    return buf.getvalue()

Path("jobs.xlsx").write_bytes(xlsx([["Company", "Role", "Location", "Apply"],
                                     ["Acme", "Software Engineer Intern", "Seattle, WA", "Apply"],
                                     ["Example Co", "Data Engineering Intern", "Boston, MA", "https://careers.example.com/jobs/9"]],
                                    {"D2": "https://job-boards.greenhouse.io/acme/jobs/123"}))
got = I.row_jobs(I.sheet_rows("jobs.xlsx"))
ok(len(got) == 2 and got[0][0] == "https://job-boards.greenhouse.io/acme/jobs/123" and got[0][1]["title"] == "Software Engineer Intern",
   ".xlsx: header row understood, link hidden behind 'Apply' text found")
Path("jobs.csv").write_text("title,company,link\nML Intern,Zed,https://nothing.example.com/y\nno link here,Foo,\n")
got = I.row_jobs(I.sheet_rows("jobs.csv"))
ok(len(got) == 1 and got[0][1]["company"] == "Zed", ".csv: rows without a link are left out")
try:
    I.sheet_rows("jobs.numbers"); ok(False, "other file types refused")
except ValueError as e:
    ok("xlsx" in str(e), "other file types refused with a clear message")

# ---- the same checks as the nightly search
cfg = tomllib.loads(Path("config.toml").read_text())
mk = lambda co, title, loc, posted=fresh, desc="Python SQL. CPT accepted.", url=None: {
    **F.job("Your link", co, title, loc, url or f"https://x.com/{co}/{title.replace(' ', '-')}", None, desc), "posted": posted}
for f in ("data/applied.json",):
    Path(f).unlink(missing_ok=True)
ledger.record(Path("applications/dummy"), mk("Sent", "Backend Intern", "Seattle, WA"), {}, by="you")
jobs = [mk("Good", "Software Engineer Intern", "Seattle, WA"), mk("Sent", "Backend Intern", "Seattle, WA"),
        mk("Stale", "ML Intern", "Austin, TX", posted=old), mk("Abroad", "SWE Intern", "London, United Kingdom"),
        mk("Orbitco", "Software Intern", "Houston, TX", desc="Must be a U.S. citizen."),
        mk("NoDate", "Data Intern", "", posted=None), mk("Senior", "Senior Staff Engineer", "Seattle, WA")]
picked, skipped = I.prepare(jobs, cfg, rank=False)
names, why = {j["company"] for j in picked}, {j["company"]: w for j, w in skipped}
ok(why.get("Sent") == "already applied", "never twice: a job already sent is skipped")
ok(why.get("Stale", "").startswith("posted 20 days ago"), "older than max_age_days: skipped")
ok(why.get("Abroad", "").startswith("outside the U.S."), "outside the U.S.: skipped")
ok("citizen" in why.get("Orbitco", "").lower(), "eligibility screen applies (citizenship)")
ok({"Good", "NoDate", "Senior"} <= names, "your own picks keep no-date and non-intern titles (your filters don't apply)")
many = [mk(f"Co{i}", "Software Engineer Intern" if i % 2 else "Research Intern", "Seattle, WA") for i in range(30)]
cfg["selection"]["top_n"], cfg["selection"]["max_research"] = 20, 5
picked, skipped = I.prepare(many, cfg, rank=True)
ok(len(picked) == 20 and sum(j["kind"] == "research" for j in picked) <= 5, "a spreadsheet keeps your best 20, at most 5 research")

# ---- watch mode: waiting for you in the browser
class FakeLive:
    def snap(self, *a, **k): pass
class FakePage:
    def bring_to_front(self): pass
f = Path("applications/acme_1"); f.mkdir(parents=True, exist_ok=True)
def answer(action):
    for _ in range(100):
        if AA.HANDOFF.exists(): break
        time.sleep(0.1)
    AA.HANDOFF_IN.write_text(json.dumps({"folder": f.name, "action": action}))
t = threading.Thread(target=answer, args=("submitted",)); t.start()
r = AA.wait_for_you(FakePage(), f, {"title": "SWE Intern", "company": "Acme"}, "a CAPTCHA appeared", FakeLive(), minutes=1)
t.join()
ok(r == "submitted" and not AA.HANDOFF.exists(), "I submitted it on the dashboard reaches the waiting application")
r = AA.wait_for_you(FakePage(), f, {"title": "SWE Intern", "company": "Acme"}, AA.CODE_STOP, FakeLive(), minutes=0.03)
ok(r == "skip", "nobody answers: the job is left for later, not sent")

t = threading.Thread(target=answer, args=("go",)); t.start()
r = AA.wait_for_you(FakePage(), f, {"title": "SWE Intern", "company": "Acme"}, AA.REVIEW, FakeLive(), minutes=1, kind="review")
t.join()
ok(r == "go", "Submit it for me (review step) reaches the waiting application")
t = threading.Thread(target=answer, args=("go",)); t.start()
r = AA.wait_for_you(FakePage(), f, {"title": "SWE Intern", "company": "Acme"}, "a CAPTCHA appeared", FakeLive(), minutes=0.05)
t.join()
ok(r == "skip", "Submit it for me only counts when it's waiting for you to check the form")

# ---- while it waits, it watches the window: you submitting it yourself gets recorded
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b = p.chromium.launch(); pg = b.new_page()
    pg.set_content("""<p>Thank you for your interest in Acme.</p><form>...</form>
      <script>setTimeout(() => document.body.innerHTML = '<p>We sent a security code to your email. Enter the code.</p>', 2500);
              setTimeout(() => document.body.innerHTML = '<h1>Thank you for applying!</h1>', 9000);</script>""")
    seen_note = []
    t0 = time.time()
    def peek():
        while time.time() - t0 < 12:
            try:
                n = json.loads(AA.HANDOFF.read_text()).get("note", "")
                if n: seen_note.append(n)
            except Exception: pass
            time.sleep(0.5)
    tp = threading.Thread(target=peek); tp.start()
    r = AA.wait_for_you(pg, f, {"title": "SWE Intern", "company": "Acme"}, AA.PRACTICE, FakeLive(), minutes=1, kind="practice")
    tp.join()
    ok(r == "submitted", "submitted it yourself during practice: noticed from the confirmation page")
    ok(any("code" in n for n in seen_note), "when the site asks for the emailed code, the dashboard says so")
    pg.set_content("<p>Thank you for your interest in Acme.</p><form>...</form>")
    r = AA.wait_for_you(pg, f, {"title": "SWE Intern", "company": "Acme"}, AA.PRACTICE, FakeLive(), minutes=0.15, kind="practice")
    ok(r == "skip", "a page that already said 'thank you for your interest' isn't taken as sent")
    b.close()

# ---- a window closed right after Submit counts as sent (to check), never as "try again"
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b = p.chromium.launch(); pg = b.new_page(); pg.set_content("<p>Submitting…</p>"); pg.close()
    outcome, verify, problem = AA.after_submit(pg, f, FakeLive())
    b.close()
ok(outcome == "SUBMITTED (check)" and "closed" in verify and problem == "", "window closed after Submit: recorded as sent, check your email")
Path("applications/acme_1/manifest.json").write_text("{}")
AA.mark_sent(f, {"title": "SWE Intern", "company": "Acme", "url": "https://x.com/acme/1"}, "auto", False, AA.CLOSED_NOTE)
ok(ledger.has_applied("Acme", "SWE Intern", "https://x.com/acme/1") and (f / "verify.flag").exists(), "and it's in the never-twice ledger")

# ---- dashboard endpoints
import dashboard as D
srv = ThreadingHTTPServer(("127.0.0.1", 0), D.H); threading.Thread(target=srv.serve_forever, daemon=True).start()
def req(method, path, body=None, raw=None):
    c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
    c.request(method, path, body=raw if raw is not None else (json.dumps(body) if body is not None else None),
              headers={"X-Job-Hunter": "1", "Content-Type": "application/json"})
    r = c.getresponse(); return r.status, json.loads(r.read() or b"{}")
st, d = req("POST", "/api/upload?name=evil.sh", raw=b"echo hi")
ok(st == 400, "upload: only .xlsx / .csv accepted")
st, d = req("POST", "/api/upload?name=../../my%20jobs.csv", raw=b"title,link\nA,https://x.com/a\n")
ok(st == 200 and d["file"].startswith("data/import/") and ".." not in d["file"] and Path(d["file"]).is_file(),
   "upload: saved under data/import with a safe name")
st, d = req("POST", "/api/import", {"links": "no links here"})
ok(st == 400, "Tailor and apply with nothing to read: explained, nothing started")
st, d = req("POST", "/api/import", {"links": "", "files": ["config.toml"]})
ok(st == 400, "only uploaded spreadsheets can be imported (no other files)")
st, d = req("POST", "/api/handoff", {"folder": "acme_1", "action": "submitted"})
ok(st == 409, "I submitted it when nothing is waiting: refused")

st, d = req("POST", "/api/tonight", {"links": "https://job-boards.greenhouse.io/acme/jobs/123"})
t = json.loads(Path("data/tonight.json").read_text())
ok(st == 200 and t["links"] == ["https://job-boards.greenhouse.io/acme/jobs/123"], "Save for tonight's run keeps your list for the night run")
st, d = req("POST", "/api/tonight/clear")
ok(not Path("data/tonight.json").exists(), "Clear: tonight's run goes back to the usual search")

# never sent with a resume under the ATS minimum (even for a job you picked yourself)
g = Path("applications/lowats_1"); g.mkdir(parents=True, exist_ok=True)
(g / "job.json").write_text(json.dumps({"title": "SWE Intern", "company": "LowAts", "url": "https://x.com/lowats/1",
                                        "posted": fresh, "source": "Greenhouse"}))
(g / "manifest.json").write_text(json.dumps({"ats_after": 73.0, "eligibility": "ok", "resume_pdf": "r.pdf"}))
AA.run(only=[g], practice=True)
ok((g / "skipped.flag").exists() and "73% is below your 75% minimum" in (g / "skipped.flag").read_text()
   and not (g / "dryrun.flag").exists(), "a 73% resume isn't used: below the 75% minimum")

# Google-style workbook: several tabs repeating jobs, links hidden behind "Apply →", login-only sites
Path("tabs.xlsx").write_bytes(xlsx([["Role", "Company", "Location", "Apply"], ["Software Engineer Intern", "Acme", "Seattle, WA", "Apply →"],
                                    ["Backend Engineer", "Bigco", "Austin, TX", "Apply →"], ["ML Intern", "Lnk", "NYC", "Apply →"]],
                                   {"D2": "https://job-boards.greenhouse.io/acme/jobs/123", "D3": "https://jobs.ashbyhq.com/handshake/0e1b2c3d-1111-2222-3333-444455556666",
                                    "D4": "https://www.linkedin.com/jobs/view/123"}))
with zipfile.ZipFile("tabs.xlsx") as z:
    tab1, rels1 = z.read("xl/worksheets/sheet1.xml"), z.read("xl/worksheets/_rels/sheet1.xml.rels")
with zipfile.ZipFile("tabs.xlsx", "a") as z:  # a second tab with the same jobs
    z.writestr("xl/worksheets/sheet2.xml", tab1)
    z.writestr("xl/worksheets/_rels/sheet2.xml.rels", rels1)
ok(len(I.sheet_tables("tabs.xlsx")) == 2, "every tab of a workbook is read")
import progress as _p; _p.event = lambda *a, **k: None
jobs, problems, from_sheet, early = I.gather([], ["tabs.xlsx"], cfg)
why = {j["company"]: w for j, w in early}
ok([j["company"] for j in jobs] == ["Acme"], "same job on two tabs read once; only internships read for a list")
ok("signed in" in why.get("Lnk", "") and "internship" in why.get("Bigco", ""), "LinkedIn left out (needs a login); full-time role left out")
ok(not I.needs_login("https://jobs.ashbyhq.com/handshake/x") and I.needs_login("https://www.linkedin.com/jobs/view/1"),
   "a startup called Handshake on Ashby isn't mistaken for a login site")

# the Results card: a plain-English headline and every reason, with what you can do about it
head = I.write_result("1 spreadsheet", 5, [], [(mk("Shield", "SWE Intern", "San Diego, CA"), "defense contractor (security screening)"),
                                               (mk("Lnk", "ML Intern", "NYC"), "linkedin.com needs you signed in to apply"),
                                               (mk("Lnk2", "Data Intern", "NYC"), "linkedin.com needs you signed in to apply"),
                                               (mk("Abroad", "SWE Intern", "North America"), "outside the U.S. (North America)")], [], {}, False)
R = json.loads(I.RESULT.read_text())
ok(head.startswith("Nothing to apply to. Of 5 jobs") and "2 need a login to apply" in head and "1 is at a defense contractor" in head,
   f"Results headline says why nothing was applied to ({head})")
ok(R["groups"][0]["reason"] == "Needs a login to apply" and "never signs in" in R["groups"][0]["advice"], "each reason comes with what you can do")

# a request's search: its own choices are labelled by what they mean, not by a fit score or the job's title
sk = lambda cat, why: {**mk("Co", "Government Affairs Intern", "Boston, MA"), "skip_category": cat, "skip_reason": why}
labels = {I.explain(I.search_reason(sk(cat, why), 1))[0] for cat, why in [("Not in this run's top 1", "fit 34"), ("Research limit (5) reached", "fit 30")]}
ok(labels == {"Not in your best matches"}, f"jobs that just missed the top 1 are 'Not in your best matches' ({labels})")
ok(I.explain(I.search_reason(sk("Not a technical role", "Government Affairs Intern"), 1))[0] == "Not a technical role",
   "a non-technical job is 'Not a technical role', not its title (nor 'Government' from the title)")
ok(I.explain(I.search_reason(sk("Not open to your degree level", "only for undergraduates (the title says so)"), 1))[0]
   == "Not open to your degree level", "undergraduate-only posting explained")
ok(I.explain("starts Winter 2027, before you're available")[0] == "Starts before you're available", "too-early term explained")

# a request in your own words
P = I.parse_request("search for a internship and apply only 1", cfg)
ok(P["count"] == 1 and not P["roles"] and not P["practice"], "'search for a internship and apply only 1' -> best 1, all roles, real")
P = I.parse_request("find 3 data science internships in Boston, practice only", cfg)
ok((P["count"], P["roles"], P["place"], P["practice"]) == (3, ["data science"], "boston", True), "count, role, place and practice understood")
P = I.parse_request("apply to five machine learning co-ops tonight", cfg)
ok(P["count"] == 5 and P["tonight"] and "machine learning" in P["roles"], "'five' and 'tonight' understood")
ok(I.parse_request("find an AI internship in Seattle WA", cfg)["place"] == "seattle", "'Seattle WA' matches jobs listed as 'Seattle, WA'")
ok(I.parse_request("apply to internships paying 40k", cfg)["count"] == int(cfg["search"]["top_n_to_tailor"]), "'40k' isn't taken as a count")
st, d = req("POST", "/api/plan", {"text": "search for a internship and apply only 1"})
ok(st == 200 and d["plan"]["count"] == 1 and "until 1 is sent" in d["plan"]["summary"], "the dashboard shows what it understood before starting")
st, d = req("POST", "/api/tonight", {"plan": {"text": "apply to 2 backend internships", "count": 99}})
t = json.loads(Path("data/tonight.json").read_text())
ok(st == 200 and t["plan"]["count"] == 2, "a request saved for tonight is re-read from your words (the page can't change it)")
Path("data/tonight.json").unlink()

# the same posting found by another link keeps its folder (and its resume): the one that was sent, else a finished one
import shutil, tailor
mk_folder = lambda name, url, *flags: (tailor.APPS / name).mkdir(parents=True, exist_ok=True) or \
    (tailor.APPS / name / "job.json").write_text(json.dumps({"url": url})) or [(tailor.APPS / name / x).write_text("x") for x in flags]
mk_folder("wing_x_aaaaaa", "https://job-boards.greenhouse.io/wing/jobs/8872471002", "manifest.json", "skipped.flag")
wing = {"company": "Wing", "title": "Data Infra Intern", "id": "bbbbbbbbbb", "url": "https://wing.com/careers/8872471002?gh_jid=8872471002"}
ok(tailor.folder_for(wing).name == "wing_x_aaaaaa", "wing.com link: the folder made from the greenhouse.io link")
mk_folder("wing_x_cccccc", "https://wing.com/careers/8872471002?gh_jid=8872471002", "manifest.json", "submitted.flag")
ok(tailor.folder_for(wing).name == "wing_x_cccccc", "two folders for it: the one that was sent")
ok(tailor.folder_for({"company": "Wing", "title": "Other Intern", "id": "dddddddddd", "url": "https://wing.com/careers/1?gh_jid=99999999"}).name
   == "wing_other-intern_dddddd", "another posting gets its own new folder")
for n in ("wing_x_aaaaaa", "wing_x_cccccc"):
    shutil.rmtree(tailor.APPS / n)

# the Results card shows each job as it is now (sent later by you, say), not as it was when the run ended
Path("applications/res_job").mkdir(parents=True, exist_ok=True)
Path("applications/res_job/manifest.json").write_text("{}"); Path("applications/res_job/dryrun.flag").write_text("x")
r = I.current_result({"picked": [{"title": "T", "company": "C", "folder": "res_job", "outcome": "practice", "why": ""}], "groups": [],
                      "practice": True, "total": 1, "headline": "old"})
ok(r["headline"] == "Your best 1 of 1: 1 filled for practice." and r["picked"][0]["outcome"] == "practice", "practice: filled for practice")
Path("applications/res_job/submitted.flag").write_text("x")
r = I.current_result({"picked": [{"title": "T", "company": "C", "folder": "res_job", "outcome": "practice", "why": ""}], "groups": [],
                      "practice": True, "total": 1, "headline": "old"})
ok(r["headline"] == "Your best 1 of 1: 1 sent." and r["picked"][0]["outcome"] == "sent", f"...then you sent it: 1 sent ({r['headline']})")

# while the next job's resume is being tailored, what you chose on the dashboard is acted on (every few seconds)
import tailor
ticks = []
tailor.TICK = lambda: ticks.append(1)
Path("applications/tick_job").mkdir(exist_ok=True)
tailor.run_claude(["sleep", "6"], Path("applications/tick_job"), 30, "Tick @ Co", 1, 1)
tailor.TICK = None
ok(len(ticks) >= 1, f"the tailoring wait calls the dashboard hook ({len(ticks)} time(s))")

# a Greenhouse embed link with only a token: read from Greenhouse under the board named on its page
API["https://boards-api.greenhouse.io/v1/boards/databricks/jobs/6865687002"] = {
    "title": "Software Engineering Intern (2027)", "company_name": "Databricks", "location": {"name": "San Francisco, CA"},
    "content": "Python.", "absolute_url": "https://databricks.com/company/careers/open-positions/job?gh_jid=6865687002", "first_published": fresh}
PAGES["https://boards.greenhouse.io/embed/job_app?token=6865687002"] = "<html><head><title>Job Application for Software Engineering Intern (2027) at Databricks</title></head></html>"
j = I.resolve("https://boards.greenhouse.io/embed/job_app?token=6865687002")
ok(j and j["source"] == "Greenhouse" and j["company"] == "Databricks" and j["title"] == "Software Engineering Intern (2027)",
   f"an embed link with only a token is read from Greenhouse ({j and (j['company'], j['title'])})")

# "apply to 2 jobs": the best keyword matches are rated by Claude first, and only good fits are tailored
import shortlist, assistant
pool = [{**mk(f"Co{i}", "Software Engineer Intern", "Seattle, WA"), "id": f"id{i:08d}xx", "kind": "technical", "fit_score": 30 - i} for i in range(6)]
F.main = lambda c, pool_=None, pool=False: (list(POOL), [])
POOL = pool
assistant.backend = lambda: "api"
shortlist.rate = lambda jobs, st, c, detail=None: {j["id"]: ({"id00000000xx": 3, "id00000001xx": 8, "id00000002xx": 9}.get(j["id"], 5), "why") for j in jobs}
picked, skipped = I.search_for({"count": 2, "terms": [], "place": ""}, cfg)
ok([j["company"] for j in picked] == ["Co2", "Co1"], f"the two Claude rates best (9 and 8) are tailored, best first ({[j['company'] for j in picked]})")
why = dict((j["company"], w) for j, w in skipped)
ok("by Claude, below" in why.get("Co0", "") and I.explain(why["Co0"])[0] == "Not a close enough match",
   f"the top keyword match Claude rates 3/10 is left out, and says why ({why.get('Co0')})")
assistant.backend = lambda: None
picked, _ = I.search_for({"count": 2, "terms": [], "place": ""}, cfg)
ok([j["company"] for j in picked] == ["Co0", "Co1"], "without Claude: the keyword order, as before")

# a job tailored on an earlier run and not sent (low ATS...) isn't picked again by a request
Path("applications/old_lowats").mkdir(parents=True, exist_ok=True)
Path("applications/old_lowats/job.json").write_text(json.dumps({"url": "https://jobs.ashbyhq.com/acme/11111111-2222-3333-4444-555555555555"}))
Path("applications/old_lowats/manifest.json").write_text("{}")
Path("applications/old_lowats/skipped.flag").write_text("low ATS: ATS 68% is below your 75% minimum")
POOL = [{**mk("Acme", "Data Intern", "Seattle, WA", url="https://jobs.ashbyhq.com/acme/11111111-2222-3333-4444-555555555555"),
         "id": "old0000000xx", "kind": "technical", "fit_score": 40}] + pool
assistant.backend = lambda: None
picked, skipped = I.search_for({"count": 1, "terms": [], "place": ""}, cfg)
why = dict((j["company"], w) for j, w in skipped)
ok(picked and picked[0]["company"] != "Acme" and I.explain(why.get("Acme", ""))[0] == "Tailored before, not sent",
   f"a job tailored before and not sent is left out, and says why ({why.get('Acme')})")

# when none of the first batch fits, the next batch is rated (a request isn't given up after 6)
POOL = [{**mk(f"Bat{i}", "Software Engineer Intern", "Seattle, WA"), "id": f"bat{i:07d}xx", "kind": "technical", "fit_score": 50 - i}
        for i in range(20)]
assistant.backend = lambda: "api"
batches = []
shortlist.rate = lambda jobs, st, c, detail=None: batches.append(len(jobs)) or {j["id"]: (8 if j["company"] == "Bat13" else 4, "w") for j in jobs}
picked, _ = I.search_for({"count": 1, "terms": [], "place": ""}, cfg)
ok([j["company"] for j in picked] == ["Bat13"] and len(batches) == 3, f"the good fit in the third batch is found ({[j['company'] for j in picked]}, {batches})")

# "apply to 3 jobs" keeps going until 3 are sent: a pick that isn't sent (not eligible on its full posting, low ATS)
# is replaced by the next best match from the same search
import tailor as T
POOL = [{**mk(f"Go{i}", "Software Engineer Intern", "Seattle, WA"), "id": f"go{i:08d}xx", "kind": "technical", "fit_score": 60 - i}
        for i in range(12)]
POOL.insert(0, {**mk("Adzco", "Software Engineer Intern", "Seattle, WA", url="https://www.adzuna.com/details/99"), "id": "adz0000000xx",
                "kind": "technical", "fit_score": 70})
assistant.backend = lambda: "api"
shortlist.rate = lambda jobs, st, c, detail=None: {j["id"]: (2 if j["company"] == "Go5" else 8, "w") for j in jobs}
NOT_SENT = {"Go1": "blocked", "Go2": "skipped", "Go4": "blocked"}
tailored = []

def fake_tailor(jobs=None, model=None):
    j = jobs[0]
    f = T.folder_for(j)
    f.mkdir(parents=True, exist_ok=True)
    (f / "job.json").write_text(json.dumps(j))
    (f / "manifest.json").write_text(json.dumps({"eligibility": "blocked" if NOT_SENT.get(j["company"]) == "blocked" else "ok"}))
    tailored.append(j["company"])
    return [] if NOT_SENT.get(j["company"]) == "blocked" else [f]

def fake_apply(only=None, watch=False, practice=False):
    for f in only:
        if NOT_SENT.get(json.loads((f / "job.json").read_text())["company"]) == "skipped":
            (f / "skipped.flag").write_text("low ATS: ATS 70% is below your 75% minimum")
        else:  # sent by itself, as auto_apply.mark_sent records it
            (f / "submitted.flag").write_text("x")
            (f / "submitted_by.txt").write_text("auto")

real_tailor, real_apply = T.main, AA.run
T.main, AA.run = fake_tailor, fake_apply
req = Path("data/import/req_goal.json")
req.parent.mkdir(parents=True, exist_ok=True)
req.write_text(json.dumps({"plan": {"count": 3, "terms": [], "place": "", "text": "apply to 3 jobs", "summary": "s"}}))
try:
    I.main(["--request", str(req)])
finally:
    T.main, AA.run = real_tailor, real_apply
r = json.loads(I.RESULT.read_text())
sent = [x["company"] for x in r["picked"] if x["outcome"] == "sent"]
ok(sent == ["Go0", "Go3", "Go6"] and tailored == ["Go0", "Go1", "Go2", "Go3", "Go4", "Go6"],
   f"3 asked for, 3 sent: the 2 not eligible and the low-ATS one were replaced, and Go5 (rated 2/10) was never tailored ({sent}, {tailored})")
ok(r["headline"].startswith("Your best 6 of") and "3 sent" in r["headline"] and "You asked for" not in r["headline"],
   f"the Results card counts all six tries ({r['headline']})")
why = dict((x["company"], x["detail"]) for g in r["groups"] for x in g["jobs"])
ok("below" in why.get("Go5", "") and all(c not in why for c in ("Go3", "Go4", "Go6")),
   f"a pick added on the way isn't listed as left out ({sorted(why)})")
ok("Adzco" not in tailored and I.explain(why.get("Adzco", ""))[0] == "Only on a site that blocks automated browsers",
   f"a job only on Adzuna (it always asks 'are you human?') isn't tailored for a send-3 request, and is listed for you ({why.get('Adzco')})")

# ...and when the matches run out first, it says so instead of pretending
POOL = [{**mk(f"Few{i}", "Software Engineer Intern", "Seattle, WA"), "id": f"few{i:07d}xx", "kind": "technical", "fit_score": 60 - i}
        for i in range(3)]
NOT_SENT, tailored = {"Few0": "blocked"}, []
T.main, AA.run = fake_tailor, fake_apply
req.write_text(json.dumps({"plan": {"count": 3, "terms": [], "place": "", "text": "apply to 3 jobs", "summary": "s"}}))
try:
    I.main(["--request", str(req)])
finally:
    T.main, AA.run = real_tailor, real_apply
r = json.loads(I.RESULT.read_text())
ok(tailored == ["Few0", "Few1", "Few2"] and "2 sent" in r["headline"] and "You asked for 3" in r["headline"],
   f"out of matches: 2 of 3 sent, and the card says so ({r['headline']})")

# [selection] until_sent = false: exactly the best N, as before
POOL = [{**mk(f"Off{i}", "Software Engineer Intern", "Seattle, WA"), "id": f"off{i:07d}xx", "kind": "technical", "fit_score": 60 - i}
        for i in range(6)]
NOT_SENT, tailored = {"Off0": "blocked"}, []
cfg_text = Path("config.toml").read_text()
Path("config.toml").write_text(cfg_text.replace("until_sent = true", "until_sent = false"))
T.main, AA.run = fake_tailor, fake_apply
try:
    I.main(["--request", str(req)])
finally:
    T.main, AA.run = real_tailor, real_apply
    Path("config.toml").write_text(cfg_text)
ok(tailored == ["Off0", "Off1", "Off2"], f"until_sent off: only the best 3 are tried ({tailored})")
ok("until 3 are sent" in I.parse_request("apply to 3 software jobs", cfg)["summary"],
   "the plan says it keeps going until 3 are sent")

# a sheet row left out by its title says why: a winter term isn't "not an internship", nor is a "Manager Intern"
s_ = dict(cfg["search"], available_from="2027-05-27", exclude=["senior", "manager", "spring 2027"])
reasons = {t: F.title_reason(t, s_) for t in ["Electrical Engineering Co-op - January 2027", "Product Manager Intern - Summer 2027",
                                               "Senior Software Engineer", "Software Engineer Intern (Summer 2027)"]}
ok(I.explain(reasons["Electrical Engineering Co-op - January 2027"])[0] == "Starts before you're available"
   and I.explain(reasons["Product Manager Intern - Summer 2027"])[0] == "Title left out by your search"
   and I.explain(reasons["Senior Software Engineer"])[0] == "Not an internship or co-op"
   and reasons["Software Engineer Intern (Summer 2027)"] == "", f"title skips give the real reason ({reasons})")

# a location field that only names a region: the posting's own "Location:" line decides
s_ = dict(cfg["search"], us_only=True, strict_us=True)
na = {"location": "North America", "description": "Project: dashboards. Location: Remote - United States or Canada. What you'll do..."}
ok(F.location_ok(F.place_text(na), s_), "'North America' with 'Location: Remote - United States or Canada' in the posting is a U.S. job")
ok(not F.location_ok(F.place_text({"location": "North America", "description": "Location: Remote - Canada"}), s_)
   and not F.location_ok(F.place_text({"location": "North America", "description": "We sell in the United States."}), s_),
   "...but not when the posting's location line names only Canada, or the U.S. is mentioned only in passing")
ok(F.place_text({"location": "Austin, TX", "description": "Location: Toronto"}) == "Austin, TX", "a U.S. location field is left as it is")
