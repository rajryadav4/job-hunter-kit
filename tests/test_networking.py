import os
JH = os.environ.get("JH_TEST_DIR", os.getcwd())
os.chdir(JH)
import inspect, re, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
sys.path.insert(0, JH)
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)
ago = lambda h: (datetime.now(timezone.utc) - timedelta(hours=h)).isoformat()

with open("answers.toml", "a") as fh:
    fh.write('''
[outreach]
school = "Example State University"
school_nickname = "Owl"
current = "MS student at Example State University"
target_titles = ["Software Engineer Intern"]
skip_titles = ["Senior"]
background = ["Built a data pipeline"]
credibility = [
  { text = "built a data pipeline over a billion rows", keywords = ["data", "pipeline", "engineer"] },
  { text = "shipped REST APIs as a backend engineer", keywords = ["backend", "api", "rest"] },
]
''')
import networking as N
import shortlist

def job(i, title, company, hours, fit, desc="", **kw):
    return {"id": i * 40, "title": title, "company": company, "location": "Seattle, WA", "url": f"https://jobs.example.com/{i}",
            "posted": ago(hours), "first_seen": ago(hours), "fit": fit, "score": int((fit or 0) * 10), "source": "Lever",
            "description": desc, **kw}

pool = {j["id"]: j for j in [
    job("a", "Data Engineer Intern", "Acme", 30, 8.0, "Join the Data Platform team to build pipelines. CPT students welcome."),
    job("b", "Backend Intern", "Beta", 2, 7.6, "Build REST APIs on our Payments team."),
    job("c", "ML Intern", "Gamma", 5, 9.0, "Must be a U.S. citizen."),
    job("d", "SWE Intern", "Delta", 5, 9.2, "We do not accept OPT or CPT candidates."),
    job("e", "Cloud Intern", "Epsilon", 24 * 20, 9.5, "Old posting."),
    job("f", "AI Intern", "Zeta", 3, None, "Unrated."),
    job("g", "QA Intern", "Eta", 3, 5.0, "Below the list."),
]}
shortlist.save(pool)

P = N.picks()
names = [p["company"] for p in P]
ok(names == ["Acme", "Beta"], f"picks: rated well, fresh, open to F-1 students; best fit plus freshness first ({names})")
a, b = P
ok(a["team"]["team"] == "Data Platform" and a["team"]["from"] == "guess", f"a team named in the posting is found before Claude ({a['team']})")
ok(a["cpt_opt"] == "Accepted" and b["cpt_opt"] == "Not mentioned", "each pick says what it says about CPT/OPT")
note = a["notes"][0]["text"]
ok(len(note) <= 200 and note.startswith("Hi [first name], I built a data pipeline over a billion rows.") and "Data Engineer Intern" in note,
   f"the note: under 200 characters, the most relevant line from your work, the exact role ({note})")
ok(b["notes"][0]["text"].startswith("Hi [first name], I shipped REST APIs"), "another role gets the line that fits it")
ok(a["notes"][1]["text"].startswith("Hi [first name], fellow Owl here!"), "alumni get the school nickname opener")
ok(not re.search(r"https?://|referr", " ".join(n["text"] for n in a["notes"]), re.I), "no links and no referral ask in the notes")
L = a["links"]
ok(set(L) == {"Hiring manager", "Team members", "Alumni", "Hiring posts"} and all(u.startswith("https://www.linkedin.com/search/") for u in L.values()),
   "LinkedIn search links only: hiring manager, team members, alumni, hiring posts")
ok("Data%20Platform" in L["Team members"] and "Seattle" in L["Team members"] and "Example%20State%20University" in L["Alumni"],
   "searches use the team, the role's city and your school")

e = N.mark("a" * 40, "Jordan Lee")
ok(e["company"] == "Acme" and N.picks()[0]["contacted"][0]["person"] == "Jordan Lee", "marking someone contacted logs them on that role")
try:
    N.mark("b" * 40, "jordan lee")
    ok(False, "someone already contacted can't be logged twice")
except ValueError as x:
    ok("already in your outreach log" in str(x), "someone already contacted can't be logged twice")
try:
    N.mark("a" * 40, "  ")
    ok(False, "a name is required")
except ValueError:
    ok(True, "a name is required")

pr = N.daily_prompt()
ok("Example State University" in pr and "fellow Owl here!" in pr and "I built a data pipeline" in pr and "Software Engineer Intern" in pr,
   "the daily prompt has your blanks filled in")
ok('until I reply' in pr.replace("before I reply", "until I reply") and "Never contact anyone already in my outreach log" in pr,
   "the daily prompt sends nothing before you reply and never contacts anyone twice")
try:
    N.find_teams()
    ok(False, "without Claude, finding teams says so")
except ValueError as x:
    ok("No Claude" in str(x), "without Claude, finding teams says so")

import dashboard
ok('"/api/app/outreach/picks"' in inspect.getsource(dashboard.H.app_get) and '"/api/app/outreach/mark"' in inspect.getsource(dashboard.H.app_post)
   and '"/api/app/outreach/teams"' in inspect.getsource(dashboard.H.app_post), "the dashboard serves picks, teams and the log")
html = Path("app.html").read_text()
ok('id="outPicks"' in html and "function renderOutreach" in html and "renderOutreach();" in html.split("async function renderNetwork")[1][:80],
   "the Networking tab opens with Today's outreach")
ok(html.count('id="coCount"') == 1 and 'id="findCount"' in html, "each count on the page has its own id")
