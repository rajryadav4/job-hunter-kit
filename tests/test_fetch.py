import os
JH = os.environ.get("JH_TEST_DIR", os.getcwd())
os.chdir(JH)
import json, sys, tomllib
from datetime import datetime, timedelta, timezone
sys.path.insert(0, JH)
import fetch_jobs as F

now = datetime.now(timezone.utc)
h = lambda hrs: (now - timedelta(hours=hrs))
iso = lambda hrs: h(hrs).isoformat().replace("+00:00", "Z")
ep = lambda hrs: int(h(hrs).timestamp())

MOCK = {
 "raw.githubusercontent.com/SimplifyJobs/Summer2027-Internships": [
   {"company_name": "Stripe", "title": "Software Engineer Intern", "locations": ["Seattle, WA"], "url": "https://stripe.com/jobs/1",
    "date_posted": ep(3), "active": True, "is_visible": True, "terms": ["Summer 2027"], "sponsorship": "Offers Sponsorship"},
   {"company_name": "Lockheed", "title": "Software Engineering Intern", "locations": ["Fort Worth, TX"], "url": "https://lm.com/1",
    "date_posted": ep(3), "active": True, "is_visible": True, "terms": ["Summer 2027"], "sponsorship": "U.S. Citizenship is Required"},
   {"company_name": "EarlyCo", "title": "Software Engineer Co-op", "locations": ["Boston, MA"], "url": "https://early.co/1",
    "date_posted": ep(3), "active": True, "is_visible": True, "terms": ["Spring 2027"]},
   {"company_name": "FallCo", "title": "Machine Learning Co-op", "locations": ["Boston, MA"], "url": "https://fall.co/1",
    "date_posted": ep(5), "active": True, "is_visible": True, "terms": ["Fall 2027"]},
   {"company_name": "ClosedCo", "title": "SWE Intern", "locations": ["NYC"], "url": "https://closed.co/1",
    "date_posted": ep(5), "active": False, "is_visible": True, "terms": ["Summer 2027"]},
 ],
 "boards-api.greenhouse.io/v1/boards/stripe": {"jobs": [
   {"title": "Backend Engineer Intern", "absolute_url": "https://stripe.com/jobs/gh?gh_jid=11", "location": {"name": "San Francisco, CA"}, "first_published": iso(2)},
   {"title": "Senior Backend Engineer", "absolute_url": "https://stripe.com/jobs/gh?gh_jid=12", "location": {"name": "Remote - US"}, "first_published": iso(2)},
   {"title": "Software Engineer Intern", "absolute_url": "https://stripe.com/jobs/gh?gh_jid=13", "location": {"name": "Dublin, Ireland"}, "first_published": iso(2)}]},
 "boards-api.greenhouse.io/v1/boards/airbnb": {"jobs": [
   {"title": "Software Engineer Intern", "absolute_url": "https://airbnb.com/gh?gh_jid=21", "location": {"name": "Remote"}, "updated_at": iso(200)}]},
 "api.lever.co/v0/postings/palantir": [
   {"text": "Software Engineer Intern", "hostedUrl": "https://jobs.lever.co/palantir/abc", "applyUrl": "https://jobs.lever.co/palantir/abc/apply",
    "categories": {"location": "New York, NY"}, "createdAt": ep(4) * 1000, "descriptionPlain": "Python, Java, distributed systems"}],
 "api.ashbyhq.com/posting-api/job-board/openai": {"jobs": [
   {"title": "Research Engineer Co-op", "location": "San Francisco", "jobUrl": "https://jobs.ashbyhq.com/openai/x", "applyUrl": "https://jobs.ashbyhq.com/openai/x/application",
    "publishedAt": iso(6), "descriptionPlain": "Python, PyTorch, machine learning"}]},
 "remoteok.com/api": [{"legal": "notice"},
   {"company": "Remotely", "position": "Python Developer Intern", "location": "Worldwide", "url": "https://remoteok.com/1", "epoch": ep(8)},
   {"company": "USRemote", "position": "Cloud Intern", "location": "Remote - USA", "url": "https://remoteok.com/2", "date": iso(8)}],
 "remotive.com": {"jobs": [{"title": "Data Engineer Intern", "company_name": "DataCo", "candidate_required_location": "USA",
   "url": "https://remotive.com/1", "publication_date": h(10).strftime("%Y-%m-%dT%H:%M:%S"), "description": "<p>SQL &amp; Python</p>"}]},
 "arbeitnow.com": {"data": [{"title": "Backend Intern", "company_name": "Berlin GmbH", "location": "Berlin", "url": "https://arbeitnow.com/1", "created_at": ep(2)}]},
 "jobicy.com": {"jobs": [{"jobTitle": "Full Stack Developer Intern", "companyName": "Jobi", "jobGeo": "USA", "url": "https://jobicy.com/1", "pubDate": h(12).strftime("%Y-%m-%d %H:%M:%S")}]},
 "himalayas.app": {"jobs": [{"title": "AI Engineer Intern", "companyName": "Hima", "locationRestrictions": ["United States"],
   "applicationLink": "https://himalayas.app/1", "pubDate": ep(10)}]},
 "themuse.com": {"results": [{"name": "Software Engineer Intern", "company": {"name": "Muse Inc"}, "locations": [{"name": "Austin, TX"}],
   "refs": {"landing_page": "https://themuse.com/1"}, "publication_date": iso(12), "contents": "<p>Java</p>"}]},
 "search_by_date?tags=story": {"hits": [{"title": "Ask HN: Who is hiring? (October 2026)", "objectID": "999"}]},
 "search_by_date?tags=comment": {"hits": [
   {"parent_id": 999, "objectID": "1001", "created_at": iso(20), "comment_text": "Acme AI | Machine Learning Intern | Seattle, WA | Onsite<p>We use Python"},
   {"parent_id": 1001, "objectID": "1002", "created_at": iso(19), "comment_text": "reply, not a job"}]},
}

def fake_get_json(url):
    for k, v in MOCK.items():
        if k in url:
            return v
    raise OSError(f"HTTP 404 for {url}")

F.get_json = fake_get_json
F.main()
jobs = json.load(open(JH + "/data/latest_jobs.json"))
got = {(j["company"], j["title"]) for j in jobs}
print("\nKEPT:", *sorted(f"{c} — {t}" for c, t in got), sep="\n  ")

def expect(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
expect(("Stripe", "Software Engineer Intern (Summer 2027)") in got, "GitHub Summer 2027 listing kept")
expect(not any(c == "Lockheed" for c, _ in got), "citizenship-required listing dropped")
expect(not any(c == "EarlyCo" for c, _ in got), "Spring 2027 term dropped")
expect(any(c == "FallCo" for c, _ in got), "Fall 2027 co-op kept")
expect(not any(c == "ClosedCo" for c, _ in got), "inactive listing dropped")
expect(not any("Senior" in t for _, t in got), "senior title excluded")
expect(not any("Dublin" in j["location"] for j in jobs), "non-US location dropped")
expect(not any(c == "airbnb" for c, _ in got), "stale (200h) posting dropped")
expect(not any(c == "Berlin GmbH" for c, _ in got), "Berlin job dropped")
expect(not any(c == "Remotely" for c, _ in got), "'Worldwide' (not US) dropped")
for src in ["Lever", "Ashby", "Remotive", "Jobicy", "Himalayas", "The Muse", "HN Who's Hiring", "RemoteOK", "Greenhouse"]:
    expect(any(j["source"] == src for j in jobs), f"{src} parsed")
expect(sum(1 for j in jobs if j["source"] == "HN Who's Hiring") == 1, "HN replies ignored")
expect(next(j for j in jobs if j["company"] == "palantir")["apply_url"].endswith("/apply"), "Lever apply URL kept")
F.main()
expect(json.load(open(JH + "/data/latest_jobs.json")) == [], "second run shows no repeats")
