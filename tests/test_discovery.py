import os
JH = os.environ.get("JH_TEST_DIR", os.getcwd())
os.chdir(JH)
import sys, json, os, re, shutil
sys.path.insert(0, JH); os.chdir(JH)
import fetch_jobs as F
from datetime import datetime, timezone, timedelta

ep = int((datetime.now(timezone.utc) - timedelta(hours=2)).timestamp())
iso = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
calls = []


def fake(url):
    calls.append(url)
    if "SimplifyJobs" in url:
        return [{"company_name": "Figma", "title": "Software Engineer Intern", "locations": ["San Francisco, CA"], "active": True,
                 "is_visible": True, "url": "https://job-boards.greenhouse.io/figma/jobs/555?utm_source=Simplify", "date_posted": ep,
                 "terms": ["Summer 2027"]},
                {"company_name": "Plaid", "title": "Backend Intern", "locations": ["New York, NY"], "active": True, "is_visible": True,
                 "url": "https://jobs.lever.co/plaid/abc-123", "date_posted": ep, "terms": ["Summer 2027"]},
                {"company_name": "Ghost Co", "title": "SWE Intern", "locations": ["Austin, TX"], "active": True, "is_visible": True,
                 "url": "https://boards.greenhouse.io/embed/job_app?for=ghostco&token=9", "date_posted": ep, "terms": ["Summer 2027"]}]
    if "vanshb03" in url:
        raise OSError("404")
    if url.endswith("/boards/figma/jobs"):
        return {"jobs": [
            {"id": 555, "title": "Software Engineer Intern", "location": {"name": "San Francisco, CA"}, "first_published": iso,
             "absolute_url": "https://figma.com/careers/555", "company_name": "Figma"},
            {"id": 777, "title": "Data Science Intern", "location": {"name": "New York, NY"}, "first_published": iso,
             "absolute_url": "https://figma.com/careers/777", "company_name": "Figma"},
            {"id": 888, "title": "Senior Software Engineer", "location": {"name": "Remote - US"}, "first_published": iso,
             "absolute_url": "https://figma.com/careers/888", "company_name": "Figma"},
            {"id": 999, "title": "Security Engineer Intern", "location": {"name": "Seattle, WA"}, "first_published": iso,
             "absolute_url": "https://figma.com/careers/999", "company_name": "Figma"}]}
    if "/boards/figma/jobs/555" in url:
        return {"content": "&lt;p&gt;Python, React. F-1 students on CPT welcome.&lt;/p&gt;" + " Build things." * 40}
    if "/boards/figma/jobs/777" in url:
        return {"content": "&lt;p&gt;SQL and Python for analytics.&lt;/p&gt;" + " Data." * 80}
    if "/boards/figma/jobs/999" in url:
        return {"content": "Must be a U.S. citizen to be considered." + " x" * 200}
    if "/boards/ghostco/jobs" in url:
        raise OSError("HTTP 404")
    if "api.lever.co/v0/postings/plaid" in url:
        return [{"text": "Backend Intern", "hostedUrl": "https://jobs.lever.co/plaid/abc-123",
                 "applyUrl": "https://jobs.lever.co/plaid/abc-123/apply", "categories": {"location": "New York, NY"},
                 "createdAt": ep * 1000, "descriptionPlain": "Go and Python. We sponsor visas. " * 20},
                {"text": "Machine Learning Intern", "hostedUrl": "https://jobs.lever.co/plaid/ml-9",
                 "applyUrl": "https://jobs.lever.co/plaid/ml-9/apply", "categories": {"location": "San Francisco, CA"},
                 "createdAt": ep * 1000, "descriptionPlain": "PyTorch. " * 50}]
    raise OSError(f"404 {url}")


F.get_json = fake
shutil.copy("config.toml", "/tmp/config.before_discovery")
try:
    txt = open("config.toml").read()
    for k in ["remoteok", "remotive", "jobicy", "himalayas", "hn_whos_hiring"]:
        txt = re.sub(rf"^{k} = true", f"{k} = false", txt, flags=re.M)
    for k in ["greenhouse", "lever", "ashby", "themuse"]:
        txt = re.sub(rf"^{k} = \[.*\]", f"{k} = []", txt, flags=re.M)
    txt = re.sub(r"(\[sources\.adzuna\][\s\S]*?)^enabled = true", r"\1enabled = false", txt, flags=re.M)
    open("config.toml", "w").write(txt)
    for f in ["data/seen.json", "data/boards.json"]:
        if os.path.exists(f):
            os.remove(f)

    F.main()
    jobs = json.load(open("data/latest_jobs.json"))
    got = {(j["company"].lower(), j["title"].split(" (")[0]): j for j in jobs}
    ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)
    print("\nkept:", sorted(got))
    fig = got.get(("figma", "Software Engineer Intern"))
    ok(fig is not None and fig["source"] == "Greenhouse", "Figma SWE Intern kept once, Greenhouse version (has full JD)")
    ok(fig is not None and fig["apply_url"] == "https://job-boards.greenhouse.io/figma/jobs/555", "apply link = Greenhouse hosted form")
    ok(sum(1 for j in jobs if j["title"].startswith("Software Engineer Intern") and j["company"].lower() == "figma") == 1,
       "no duplicate of the GitHub listing")
    ok(("figma", "Data Science Intern") in got, "found Figma internship NOT on any list (via discovered board)")
    ok(not any("Senior" in t for _, t in got), "senior role filtered")
    ok(("figma", "Security Engineer Intern") not in got, "citizenship-required internship screened out using the fetched JD")
    ok(("plaid", "Machine Learning Intern") in got, "found extra Plaid internship via discovered Lever board")
    b = json.load(open("data/boards.json"))
    ok({"figma", "ghostco"} <= set(b["greenhouse"]) and "plaid" in b["lever"], "boards saved in data/boards.json")
    ok(not any("/boards/figma/jobs/888" in u for u in calls), "no detail fetch for non-intern titles")
    rep = open(open("data/latest_report.txt").read().strip()).read()
    ok("Company job boards known" in rep and "Skipped for eligibility" in rep, "report shows boards + eligibility sections")
    F.ERRORS.clear(); F.main(); F.ERRORS.clear(); F.main()
    b = json.load(open("data/boards.json"))
    ok(b["greenhouse"]["ghostco"]["fails"] >= 2, "dead board counted as failing")
    calls.clear(); F.main()
    ok(not any("ghostco" in u for u in calls), "dead board dropped after 2 failures")
    ok(json.load(open("data/latest_jobs.json")) == [], "later runs: no repeats")
finally:
    shutil.copy("/tmp/config.before_discovery", "config.toml")
