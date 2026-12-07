import os
JH = os.environ.get("JH_TEST_DIR", os.getcwd())
os.chdir(JH)
import inspect, json, sys, tomllib
from datetime import datetime, timedelta, timezone
from pathlib import Path
sys.path.insert(0, JH)
import fetch_jobs as F
import import_jobs, shortlist, webapp
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)
iso = lambda d: (datetime.now(timezone.utc) - timedelta(days=d)).isoformat()
cfg = tomllib.loads(Path("config.toml").read_text())


def job(title="Software Engineer Intern", company="Acme", location="Seattle, WA", url="https://jobs.example.com/1",
        description="", posted=None):
    return {"title": title, "company": company, "location": location, "url": url, "apply_url": "", "description": description,
            "posted": posted if posted is not None else iso(1), "source": "Greenhouse", "sponsorship": ""}


f = F.work_facts(job(description="We do not offer visa sponsorship. CPT students are welcome. Pay: $42/hr."))
ok(f == {"cpt_opt": "Accepted", "sponsorship": "No visa sponsorship, but CPT/OPT students welcome", "citizenship": "No citizenship requirement mentioned",
         "pay": "Paid ($42/hr)", "citizens_only": False}, f"facts: no sponsorship but CPT welcome, paid with its rate ({f})")
f = F.work_facts(job(description="Applicants must be a U.S. citizen."))
ok(f["citizens_only"] and f["citizenship"] == "U.S. citizens / U.S. persons only", "facts: U.S. citizens only")
ok(F.work_facts(job(description="We do not accept OPT candidates."))["cpt_opt"] == "Not accepted", "facts: CPT/OPT refused")
ok(F.work_facts(job(description="We are unable to sponsor visas."))["cpt_opt"].startswith("Unclear"), "facts: no sponsorship, CPT/OPT unclear")
ok(F.work_facts(job(description="Build things."))["cpt_opt"] == "Not mentioned", "facts: CPT/OPT not mentioned")
f = F.work_facts(job(description="Requires an active Secret clearance."))
ok(f["citizens_only"] and f["citizenship"] == "Security clearance needed", "facts: a clearance counts as citizens only")
f = F.work_facts(job(description="This is an unpaid internship. Visa sponsorship is available."))
ok(f["pay"] == "Unpaid" and f["sponsorship"] == "Offers visa sponsorship", "facts: unpaid, and offers sponsorship")
f = F.work_facts(job(description="Build things."))
ok(f["sponsorship"] == "Not mentioned" and f["pay"] == "Not mentioned"
   and f["citizenship"] == "No citizenship requirement mentioned", "facts: nothing said, so 'not mentioned'")
ok(F.work_facts(job(description="Competitive salary and benefits."))["pay"] == "Paid (amount not listed)", "facts: paid, no amount")

ok(F.hard_stop(job(description="Must be a U.S. citizen.")).startswith("U.S. citizenship"), "hard stop: U.S. citizenship")
ok(F.hard_stop(job(url="https://acme.wd5.myworkdayjobs.com/x")).startswith("account required"), "hard stop: a site that needs an account")
ok(F.hard_stop(job(description="Active Secret clearance required.")).startswith("security screening"), "hard stop: clearance")
ok(F.hard_stop(job(description="We do not sponsor visas.", location="London, UK", posted=iso(90))) == "",
   "not a hard stop: no sponsorship, abroad, old")

tricky = [
    job(company="Old", url="https://jobs.example.com/old", posted=iso(60)),
    job(company="Far", url="https://jobs.example.com/far", location="Toronto, Canada"),
    job(company="NoSpon", url="https://jobs.example.com/nospon", description="We will not sponsor visas for this role."),
    job(company="Citizen", url="https://jobs.example.com/cit", description="Must be a U.S. citizen."),
    job(company="Wall", url="https://acme.wd5.myworkdayjobs.com/job/1"),
]
picked, skipped = import_jobs.prepare([dict(j) for j in tricky], cfg, rank=False)
ok(picked == [] and len(skipped) == 5, f"without a tap of your own: all five held back by your rules ({len(skipped)})")
picked, skipped = import_jobs.prepare([dict(j) for j in tricky], cfg, rank=False, anyway=True)
names = sorted(j["company"] for j in picked)
ok(names == ["Far", "NoSpon", "Old"], f"your Apply tap: old, abroad and no-sponsorship jobs are tried anyway ({names})")
ok(all(j.get("anyway") for j in picked), "each one carries the 'your own tap' mark for tailoring and applying")
why = {j["company"]: w for j, w in skipped}
ok(why.get("Citizen", "").startswith("U.S. citizenship") and why.get("Wall", "").startswith("account required"),
   f"your Apply tap still never tries citizens-only or account-wall jobs ({why})")
picked, _ = import_jobs.prepare([dict(tricky[0])], cfg, rank=True, anyway=True)
ok(picked == [], "a spreadsheet or tonight's list never skips your rules")

pool = {
    "a" * 40: {"id": "a" * 40, "title": "Software Engineer Intern", "company": "Open", "location": "Seattle, WA",
               "url": "https://jobs.example.com/a", "posted": iso(1), "fit": 8.0, "source": "Lever",
               "description": "CPT students welcome. $40 - $45 /hr."},
    "b" * 40: {"id": "b" * 40, "title": "Data Intern", "company": "Citizens", "location": "Austin, TX",
               "url": "https://jobs.example.com/b", "posted": iso(1), "fit": 9.0, "source": "Lever",
               "description": "Must be a U.S. citizen to be considered."},
}
shortlist.save(pool)
feed = webapp.jobs_feed()["jobs"]
by = {j["company"]: j for j in feed}
ok(set(by) == {"Open", "Citizens"} and by["Citizens"]["facts"]["citizens_only"],
   "citizens-only jobs show in the feed, marked, so the filter can hide them")
fa = by["Open"]["facts"]
ok(fa["sponsorship"] == "CPT/OPT students welcome" and fa["pay"].startswith("Paid ($40") and not fa["citizens_only"],
   f"each job in the feed says what it says about sponsorship, citizenship and pay ({fa})")

import auto_apply, dashboard, tailor
ok('"--anyway"' in inspect.getsource(dashboard.run_queue), "the apply queue (your Apply taps) runs with --anyway")
src = inspect.getsource(auto_apply.run)
ok("hard_stop if anyway else screen" in src and "and not anyway" in src, "applying: your own tap skips the age and ATS minimums")
ok("YOUR OWN PICK" in inspect.getsource(tailor.main), "tailoring: your own tap is only blocked by citizenship or clearance")
html = Path("app.html").read_text()
ok("Visa sponsorship" in html and "U.S. citizenship" in html and "f.pay" in html, "job details show sponsorship, citizenship, pay")
