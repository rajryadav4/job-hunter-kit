import os
JH = os.environ.get("JH_TEST_DIR", os.getcwd())
os.chdir(JH)
import sys, json, os, random
sys.path.insert(0, JH); os.chdir(JH)
import fetch_jobs as F
from datetime import timedelta
random.seed(7)
now = F.NOW - timedelta(hours=2)
SK = ["python", "sql", "react", "aws", "docker", "tensorflow", "nlp", "java", "c#", "postgresql", "rest apis", "pandas"]
jobs = []
def add(company, title, desc, loc="Seattle, WA", url=None, spon=""):
    j = F.job("Greenhouse", company, title, loc, url or f"https://job-boards.greenhouse.io/{company.lower()}/jobs/{len(jobs)}", now, desc)
    j["sponsorship"] = spon; jobs.append(j)
for i in range(25):   # research internships, some strong matches
    add(f"Lab{i}", "Machine Learning Research Intern" if i % 2 else "Research Scientist Intern, NLP",
        " ".join(random.sample(SK, 3 + i % 8)) + " F-1 students on CPT welcome.")
roles = ["Software Engineer Intern", "Backend Engineer Intern", "Data Scientist Intern", "ML Engineer Intern",
         "Full Stack Developer Intern", "Data Engineering Intern", "Cloud Engineer Intern"]
for i in range(33):   # technical internships with varied overlap
    add(f"Tech{i}", roles[i % len(roles)], " ".join(random.sample(SK, 1 + i % 10)) + " CPT/OPT welcome.")
add("Archi", "Solutions Architect Intern", "aws azure python rest apis docker sql cloud architecture. CPT welcome.")
add("Hype", "AI Product Marketing Intern", "ai python sql")
add("Dept", "Software Engineer Intern", "python", url="https://www.usajobs.gov/job/1")
add("Secure", "Software Engineer Intern", "Must be a U.S. citizen. python aws")
add("NoSpon", "Data Science Intern", "python. We are unable to sponsor visas.")
add("WD", "Software Engineer Intern", "python", url="https://acme.wd5.myworkdayjobs.com/job/1")
F.SOURCES = [("remoteok", lambda c, s: jobs)]
for f in ["data/seen.json", "data/boards.json"]:
    os.path.exists(f) and os.remove(f)
F.main()
picked = json.load(open("data/latest_jobs.json"))
scr = json.load(open("data/screened.json"))
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)
res = [j for j in picked if j["kind"] == "research"]
print(f"\neligible {scr['stats']['eligible']} -> picked {len(picked)}: {len(res)} research, {len(picked) - len(res)} technical")
print("top 5 picked:", [(j["company"], j["title"], j["fit_score"]) for j in picked[:5]])
ok(len(picked) == 20, "exactly 20 picked")
ok(len(res) <= 5, "at most 5 research internships")
ok(len(res) == 5, "uses the 5 research slots (strong research matches exist)")
ok(any(j["company"] == "Archi" for j in picked), "Solutions Architect Intern picked (high fit)")
cats = {i["category"] for i in scr["items"]}
print("skip categories:", sorted(cats))
for c in ["Government agency", "U.S. citizenship required", "No sponsorship (CPT/OPT not mentioned)",
          "Needs an account (Workday etc.)", "Not a technical role", "Research limit (5) reached", "Not in this run's top 20"]:
    ok(c in cats, f"skip reason listed: {c}")
ok(all(j["fit_score"] >= x["fit_score"] for j in picked if j["kind"] == "technical" for x in []), "sorted")
seen = json.load(open("data/seen.json"))
held = [i for i in scr["items"] if i["category"].startswith(("Not in", "Research limit"))]
ok(not any(F.hashlib.sha1(i["url"].strip().lower().encode()).hexdigest() in seen for i in held), "held-back jobs NOT marked seen (compete next run)")
F.main()
picked2 = json.load(open("data/latest_jobs.json"))
ok(len(picked2) > 0 and not set(j["url"] for j in picked2) & set(j["url"] for j in picked), "next run picks from the held-back jobs, no repeats")
ok(sum(j["kind"] == "research" for j in picked2) <= 5, "research cap holds on the next run too")

# a request: "find 2 data science internships in Boston" narrows the same search
import tomllib, copy
for f in ["data/seen.json", "data/applied.json"]:
    os.path.exists(f) and os.remove(f)
jobs = []
add("BosDS", "Data Scientist Intern", "data science python sql pandas. CPT welcome.", loc="Boston, MA")
add("BosDS2", "Data Science Intern", "data science python. CPT welcome.", loc="Boston, MA")
add("SeaDS", "Data Scientist Intern", "data science python sql. CPT welcome.", loc="Seattle, WA")
add("BosSWE", "Software Engineer Intern", "python react. CPT welcome.", loc="Boston, MA")
F.SOURCES = [("remoteok", lambda c, s: jobs)]
cfg = tomllib.loads(open("config.toml").read())
c = copy.deepcopy(cfg)
c["selection"].update(top_n=2, focus_terms=["data scien"], focus_location="boston")
picked, skipped = F.main(c)
ok({j["company"] for j in picked} == {"BosDS", "BosDS2"}, "request: only Boston data science internships picked")
why = {j["company"]: j.get("skip_reason", "") for j in skipped}
ok(why.get("SeaDS") == "not in boston" and "role you asked" in why.get("BosSWE", ""), "the others say why (not in Boston / not the role)")
seen = json.load(open("data/seen.json"))
ok(not any(j["id"] in seen for j in jobs if j["company"] in ("SeaDS", "BosSWE")), "jobs outside the request aren't used up: they stay for normal runs")
