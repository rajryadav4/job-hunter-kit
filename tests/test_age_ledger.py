import os
JH = os.environ.get("JH_TEST_DIR", os.getcwd())
os.chdir(JH)
import sys, os, json, shutil
sys.path.insert(0, JH); os.chdir(JH)
import fetch_jobs as F, ledger
from datetime import timedelta
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)
for f in ["data/seen.json", "data/boards.json", "data/first_seen.json", "data/applied.json"]:
    os.path.exists(f) and os.remove(f)
d = lambda days: F.NOW - timedelta(days=days)
def J(co, title, posted, url=None):
    j = F.job("Greenhouse", co, title, "Seattle, WA", url or f"https://job-boards.greenhouse.io/{co.lower()}/jobs/1", posted,
              "python sql react aws. CPT welcome."); return j
batch = [J("Fresh", "Software Engineer Intern", d(1)), J("FourDay", "Data Scientist Intern", d(4)),
         J("SixDay", "Backend Engineer Intern", d(6)), J("Old", "ML Engineer Intern", d(10)),
         J("NoDate", "Cloud Engineer Intern", None)]
F.SOURCES = [("remoteok", lambda c, s: batch)]
F.main()
got = {j["company"] for j in json.load(open("data/latest_jobs.json"))}
print("kept:", sorted(got))
ok({"Fresh", "FourDay", "NoDate"} <= got, "posted 1 and 4 days ago kept; undated kept (first seen now)")
ok(not {"SixDay", "Old"} & got, "posted 6 and 10 days ago dropped")
nd = next(j for j in json.load(open("data/latest_jobs.json")) if j["company"] == "NoDate")
ok(nd.get("posted_estimated") is True, "undated job marked 'first seen' date")

# an undated listing first seen 6 days ago is too old now
fs = json.load(open("data/first_seen.json"))
stale = J("StaleRepost", "Software Engineer Intern", None, "https://x.com/stale")
fs[F.hashlib.sha1(stale["url"].encode()).hexdigest()] = d(6).isoformat()
json.dump(fs, open("data/first_seen.json", "w"))
F.SOURCES = [("remoteok", lambda c, s: [stale])]; F.main()
ok(json.load(open("data/latest_jobs.json")) == [], "undated listing first seen 6 days ago is dropped")

# ---- ledger: never twice
os.makedirs("applications/tmpapp", exist_ok=True)
ledger.record("applications/tmpapp", {"company": "Figma", "title": "Software Engineer Intern (Summer 2027)",
              "url": "https://job-boards.greenhouse.io/figma/jobs/555", "posted": d(2).isoformat(), "source": "Greenhouse"})
ok(ledger.has_applied("Figma", "Software Engineer Intern", "https://other.site/x") is not None, "same company+title on another site = already applied")
ok(ledger.has_applied("figma", "Software Engineer Intern (Fall 2027)", "") is not None, "case and season suffix ignored")
ok(ledger.has_applied("Figma", "Data Science Intern", "https://job-boards.greenhouse.io/figma/jobs/555") is not None, "same link = already applied")
ok(ledger.has_applied("Figma", "Data Science Intern", "https://x/y") is None, "different role at same company is allowed")
ok(ledger.has_applied("Figma, Inc.", "Software Engineer Intern", "https://www.adzuna.com/details/1") is not None
   and ledger.in_index(ledger.index(), "Figma Inc", "Software Engineer Intern", "https://www.adzuna.com/details/1"),
   "'Figma, Inc.' on a job board is the same employer as 'Figma' (never twice)")
ok(ledger.has_applied("Figmatic", "Software Engineer Intern", "") is None and ledger.same_key("The Company", "X") == "thecompany|x",
   "...but a different company isn't, and a name made only of 'The Company' is kept whole")
e = ledger.load()[0]
ok(e["age_days"] is not None and 1.9 <= e["age_days"] <= 2.1, f"age when applied recorded ({e['age_days']} days)")
ledger.record("applications/tmpapp", {"company": "Figma", "title": "Software Engineer Intern", "url": "https://z"})
ok(len(ledger.load()) == 1, "recording the same job again doesn't duplicate")
os.remove("data/seen.json")   # even with search memory wiped...
F.SOURCES = [("remoteok", lambda c, s: [J("Figma", "Software Engineer Intern", d(1), "https://new.link/figma")])]; F.main()
ok(json.load(open("data/latest_jobs.json")) == [], "...an already-applied job never comes back from the search")
st = json.load(open("data/screened.json"))["stats"]
ok(st.get("already_applied") == 1, "search counts it as already applied")
shutil.rmtree("applications/tmpapp")

# the same job under two employer names
os.makedirs("applications/tmpapp2", exist_ok=True)
ledger.record("applications/tmpapp2", {"company": "LinkedIn Job Wrapping", "title": "AI Engineering Intern",
              "url": "https://job-boards.greenhouse.io/artefactlinkedin/jobs/8958074002"})
ok(ledger.has_applied("Artefact North America", "AI Engineering Intern", "https://www.adzuna.com/details/5976765583") is not None
   and ledger.in_index(ledger.index(), "Artefact North America", "AI Engineering Intern", "https://www.adzuna.com/details/5976765583"),
   "the same job under another employer name ('artefact' in the board's link 'artefactlinkedin') = already applied")
ok(ledger.has_applied("Acme North America", "AI Engineering Intern", "https://www.adzuna.com/details/7") is None
   and not ledger.in_index(ledger.index(), "Acme North America", "AI Engineering Intern", "https://www.adzuna.com/details/7"),
   "...but another company with the same title, sharing only words like 'North America', isn't")
ok(ledger.same_employer("Generac", "https://www.adzuna.com/details/1", "Generac Power Systems", "https://www.adzuna.com/details/2")
   and not ledger.same_employer("Data Systems Group", "", "Cloud Systems Inc", ""), "employer names compared by their distinctive words")
shutil.rmtree("applications/tmpapp2")

# CSV in Tsenta's tracker format: export what Job Hunter sent, import what Tsenta sent (never twice covers both)
import csv as _csv
from pathlib import Path
before = len(ledger.load())
Path("data/tsenta_in.csv").write_text(
    "Company Name,Job Title,Status,Applied Date,Job URL,Notes,Job Description\n"
    "Nasdaq,Intelligent Automation Intern,Applied,2026-12-04,https://nasdaq.wd1.myworkdayjobs.com/x/job/1,,JD text\n"
    "Yazaki,\"Intern, IT Administration\",Rejected,2026-12-03,https://yazaki.example/job/2,,\n"
    "Figma,Software Engineer Intern,Applied,2026-12-01,https://other.site/x,,\n", encoding="utf-8")
added, skipped = ledger.import_csv("data/tsenta_in.csv")
ok((added, skipped) == (2, 1) and len(ledger.load()) == before + 2, f"Tsenta's CSV: 2 new applications added, the one already there skipped ({added}, {skipped})")
ya = ledger.has_applied("Yazaki", "Intern, IT Administration", "")
ok(ya and ya["by"] == "tsenta" and ya.get("response") == "rejected" and ya["applied_at"].startswith("2026-12-03"),
   "an imported application keeps its date, its Rejected status and who sent it")
ok(ledger.has_applied("Nasdaq", "Intelligent Automation Intern", "https://nasdaq.wd1.myworkdayjobs.com/x/job/1") is not None,
   "a job Tsenta applied to now counts as applied (never twice)")
n = ledger.export_csv("data/jh_out.csv")
rows = list(_csv.DictReader(open("data/jh_out.csv", newline="", encoding="utf-8")))
ok(n == len(rows) == before and list(rows[0]) == ledger.CSV_COLUMNS and not any(r["Company Name"] == "Yazaki" for r in rows),
   f"export: Tsenta's columns, Job Hunter's own applications only, nothing that came from Tsenta ({n})")
ok(ledger.import_csv("data/tsenta_in.csv") == (0, 3), "importing the same CSV again adds nothing")

# the same posting under two links and titles (Ashby ".../<id>" and ".../<id>/application?embed=true")
AG = "https://jobs.ashbyhq.com/agzen/4cff4edd-3e9a-4ea1-8138-80c7241a2d3a"
ok(ledger.posting_id(AG) == ledger.posting_id(AG + "/application?embed=true") == "ashby:4cff4edd-3e9a-4ea1-8138-80c7241a2d3a",
   "Ashby posting ID is the same with or without /application")
ok(ledger.posting_id("https://wing.com/careers/88?gh_jid=8872471002") == ledger.posting_id(
    "https://job-boards.greenhouse.io/wing/jobs/8872471002") == "greenhouse:8872471002", "Greenhouse gh_jid on a company page = its board link")
ok(ledger.posting_id("https://example.com/jobs/12345?token=777777") == "", "no posting ID for other sites")
ledger._save([{"company": "AgZen", "title": "Software Engineering Co-op", "key": ledger.job_key("AgZen", "Software Engineering Co-op"),
               "url": AG, "posted": d(2).isoformat()}])
ok(ledger.has_applied("AgZen", "Software Engineer Co-op", AG + "/application?embed=true") is not None,
   "same posting, other link and title = already applied")
ok(ledger.in_index(ledger.index(), "AgZen", "Software Engineer Co-op", AG + "/application?embed=true"), "...in the fast check too")
ledger._save([])
os.remove("data/seen.json")
F.SOURCES = [("remoteok", lambda c, s: [
    F.job("Ashby", "agzen", "Software Engineering Co-op", "Somerville, MA", AG, d(1), "python sql react aws. CPT welcome."),
    F.job("Ashby", "AgZen", "Software Engineer Co-op", "Somerville, MA", AG + "/application?embed=true", d(1), "python sql react aws. CPT welcome.")])]
F.main()
ok(len(json.load(open("data/latest_jobs.json"))) == 1, "a search finds that posting once, not twice")

# terms that start before you're available ([search] available_from)
av = {"available_from": "2027-05-27"}
for title, early in [("Software Engineering Intern - 2027 Winter Term", True), ("Software Engineering Internship (Jan - Apr 2027)", True),
                     ("Software Engineer Intern (Summer 2026)", True), ("Spring 2027 Co-op", True),
                     ("Software Engineer Intern - Summer 2027", False), ("Data Science Intern — Spring & Summer 2027", False),
                     ("Fall 2027 Co-op", False), ("Software Engineer Intern", False), ("Summer 2027 Intern (May - Aug)", False)]:
    ok(bool(F.too_early(title, av)) == early, f"{title!r}: {'starts too early' if early else 'kept'}")
ok(F.too_early("Winter 2027 Co-op", {}) == "", "no available_from: nothing is dropped")
s0 = {**F.tomllib.load(open("config.toml", "rb"))["search"], **av}
ok(not F.title_ok("Software Engineering Intern - 2027 Winter Term", s0) and F.title_ok("Software Engineer Intern - Summer 2027", s0),
   "the search's title filter drops a too-early term")

# sites that turn away automated browsers are picked after every other match
os.remove("data/seen.json")
cfg1 = F.tomllib.load(open("config.toml", "rb")); cfg1.setdefault("selection", {})["top_n"] = 1
F.SOURCES = [("remoteok", lambda c, s: [
    F.job("SmartRecruiters", "BigFit", "Software Engineer Intern", "Seattle, WA", "https://jobs.smartrecruiters.com/BigFit/744000000000001-swe",
          d(1), "python sql react aws docker git java javascript machine learning. CPT welcome."),
    F.job("Greenhouse", "SmallFit", "Software Engineer Intern", "Seattle, WA", "https://job-boards.greenhouse.io/smallfit/jobs/4000001",
          d(1), "python. CPT welcome.")])]
F.main(cfg1)
ok([j["company"] for j in json.load(open("data/latest_jobs.json"))] == ["SmallFit"], "SmartRecruiters job picked after a Greenhouse one")

# a listing with no text of its own (the GitHub lists): its real posting is read before the checks
import import_jobs as I
real = {"https://job-boards.greenhouse.io/heygen/jobs/4540716007": F.job("Greenhouse", "HeyGen", "Software Engineer Intern (Winter 2027)",
            "San Francisco, CA", "https://job-boards.greenhouse.io/heygen/jobs/4540716007", d(700), "x " * 150),
        "https://boards.greenhouse.io/acme/jobs/7000001": F.job("Greenhouse", "Acme", "Software Engineer Intern (Summer 2027)",
            "Seattle, WA", "https://boards.greenhouse.io/acme/jobs/7000001", d(3), "python sql react aws docker. CPT welcome. " * 8)}
I.resolve = lambda url, hint=None: real.get(url)
os.remove("data/seen.json")
F.SOURCES = [("remoteok", lambda c, s: [F.job("GitHub", "HeyGen", "Software Engineer Intern", "San Francisco, CA",
                                               "https://job-boards.greenhouse.io/heygen/jobs/4540716007", d(1), ""),
                                         F.job("GitHub", "Acme Inc", "Software Engineer Intern", "Seattle, WA",
                                               "https://boards.greenhouse.io/acme/jobs/7000001", d(1), "")])]
F.main()
got = {j["company"]: j for j in json.load(open("data/latest_jobs.json"))}
ok("HeyGen" not in got, "a list job whose real posting is Winter 2027 and from 2024 is dropped")
ok("Acme Inc" in got and "CPT welcome" in got["Acme Inc"]["description"] and got["Acme Inc"]["company"] == "Acme Inc",
   "...and one that fits gets the posting's text (its company name from the list stays)")
os.remove("data/seen.json")
F.SOURCES = [("remoteok", lambda c, s: [J("Poolco", "Software Engineer Intern", d(1), "https://x.com/poolco")])]
F.main(pool=True)
ok(not any("poolco" in k for k in json.load(open("data/seen.json"))), "a pool search (your top list) doesn't hide its jobs from your next search")

# a list's short link that leads to Workday: the account wall is seen before anything is tailored
PAGES_AT = {"https://go.vansh.nyc/e3": ("https://cisco.wd5.myworkdayjobs.com/Cisco_Careers/job/X", ""),
            "https://go.vansh.nyc/Sr": ("https://seagatecareers.com/job/Bloomington-Intern/15363-en_US/",
                                        '<script src="https://rmkcdn.successfactors.com/b756c600/x.js"></script>'),
            "https://go.vansh.nyc/ak": ("https://jobs.smartrecruiters.com/llnlish/3743990016166026", ""),
            "https://go.vansh.nyc/Qi": ("https://apply.clearcompany.com/americo?jobId=6f5dc318",
                                        '<script src="https://apply.clearcompany.com/js/v1/career-site.js"></script>')}
F.final_page = lambda url: PAGES_AT.get(url, ("", ""))
os.remove("data/seen.json")
F.SOURCES = [("remoteok", lambda c, s: [F.job("GitHub vanshb03", "Ciscoish", "Software Engineer Intern", "San Jose, CA",
                                               "https://go.vansh.nyc/e3", d(1), "")])]
F.main()
st = json.load(open("data/screened.json"))
ok(json.load(open("data/latest_jobs.json")) == [] and any(i["company"] == "Ciscoish" and "account required" in i["reason"] for i in st["items"]),
   "a short link that redirects to Workday is skipped as needing an account")

# ...and one that leads to a company career site run by a sign-in system (SuccessFactors...), told by the page itself;
# a career site you can apply on without an account (ClearCompany) is kept
os.remove("data/seen.json")
F.SOURCES = [("remoteok", lambda c, s: [F.job("GitHub vanshb03", "Seagateish", "Machine Learning Intern", "Bloomington, MN",
                                               "https://go.vansh.nyc/Sr", d(1), ""),
                                         F.job("GitHub vanshb03", "Americoish", "Software Development Intern", "Kansas City, MO",
                                               "https://go.vansh.nyc/Qi", d(1), "")])]
F.main()
st = json.load(open("data/screened.json"))
why = {i["company"]: i["reason"] for i in st["items"]}
kept = [j["company"] for j in json.load(open("data/latest_jobs.json"))]
ok("SuccessFactors" in why.get("Seagateish", "") and "Seagateish" not in kept,
   f"a short link to a SuccessFactors career site is skipped before tailoring ({why.get('Seagateish')})")
ok("Americoish" in kept, f"a career site that needs no account is kept ({kept})")

# a short link to SmartRecruiters (asks "are you human?"): the job keeps where its link leads, so it's ranked last and a
# send-N request leaves it out
os.remove("data/seen.json")
F.SOURCES = [("remoteok", lambda c, s: [F.job("GitHub vanshb03", "Labish", "HPC Engineer Intern", "Livermore, CA",
                                               "https://go.vansh.nyc/ak", d(1), "")])]
F.main()
got = {j["company"]: j for j in json.load(open("data/latest_jobs.json"))}
ok("smartrecruiters" in got.get("Labish", {}).get("apply_url", "") and F.human_check_site(got["Labish"]),
   f"a short link's real address (SmartRecruiters) is kept for the checks ({got.get('Labish', {}).get('apply_url')})")
ok(F.career_wall('<a href="https://careers-x.icims.com/jobs/1/login">') == "iCIMS" and F.career_wall("avature.portal.name") == "Avature"
   and F.career_wall('<script src="https://app.eightfold.ai/x.js">') == "Eightfold" and F.career_wall("<html>Apply</html>") == "",
   "iCIMS, Avature and Eightfold career sites are told apart; a plain page isn't")
