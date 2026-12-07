import os
JH = os.environ.get("JH_TEST_DIR", os.getcwd())
os.chdir(JH)
import inspect, sys
from datetime import datetime, timedelta, timezone
sys.path.insert(0, JH)
os.environ["JH_NTFY_TOPIC"] = "jobhunter-test0123456789abcdef"
os.environ["JH_DASHBOARD_KEY"] = "k" * 32
import notify, shortlist, webapp
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)

ids = ["a" * 40, "b" * 40]
cmd = "apply " + ",".join(ids)
body = f"{cmd} {notify.sign(cmd)}"
ok(notify.parse_action(body) == ("apply", ids), "a signed Apply request from the phone is accepted")
ok(notify.parse_action(body.replace("a" * 40, "c" * 40)) is None, "a changed request (other jobs) is refused")
ok(notify.parse_action(f"{cmd} {'0' * 32}") is None, "a request without the right signature is refused")
ok(notify.parse_action("delete everything now") is None, "anything that isn't an Apply request is ignored")
os.environ["JH_DASHBOARD_KEY"] = ""
ok(notify.parse_action(body) is None, "no dashboard key on this Mac: no request is accepted")
os.environ["JH_DASHBOARD_KEY"] = "k" * 32
ok(notify.action_topic() == "jobhunter-test0123456789abcdef-do", "the buttons use their own topic")

h = notify.action_header([("view", "Open best posting", "https://x.example/1"), ("http", "Apply to these 2", "https://ntfy.sh/t-do", body),
                          ("view", "Open New jobs", "http://127.0.0.1:8787/#new"), ("view", "Fourth", "https://x.example/4")])
import json as _json
hj = _json.loads(h)
ok(len(hj) == 3 and hj[1] == {"action": "http", "label": "Apply to these 2", "url": "https://ntfy.sh/t-do", "method": "POST", "body": body, "clear": True},
   f"at most 3 buttons, in ntfy's JSON format, the job ids' commas kept whole ({h[:80]})")
ok(h.isascii(), "the button header is plain ASCII")

ok(notify.jobs_alert([]) == "", "nothing new: no alert at all")
jobs = [{"id": "a" * 40, "title": "Analytics Intern", "company": "Zeno", "location": "Chicago, IL", "url": "https://jobs.example.com/a",
         "fit": 8.4, "description": "Pay Rate: $18.00 USD/hr. CPT students welcome."},
        {"id": "b" * 40, "title": "Data Intern", "company": "Beta", "location": "Remote, US", "url": "https://jobs.example.com/b",
         "fit": 9.1, "description": "We do not sponsor visas."}]
t = notify.jobs_alert(jobs, hours_old=lambda j: 2)
ok(t.index("Data Intern") < t.index("Analytics Intern"), "the best match comes first")
ok("⭐ 8.4/10 · **Analytics Intern** at Zeno" in t and "📍 Chicago, IL" in t and "💵 $18.00 USD/hr" in t
   and "🎓 CPT/OPT: accepted ✅" in t and "⏱ 2 h ago" in t, f"each job: score, title, company, place, pay, CPT/OPT, age ({t[:160]!r})")
ok("🎓 CPT/OPT: unclear ⚠️" in t, "a job that doesn't sponsor and doesn't mention CPT/OPT is flagged as unclear")
many = [{**jobs[0], "id": f"{i:040x}", "title": f"Intern {i}"} for i in range(7)]
ok("…and 2 more on the New jobs tab" in notify.jobs_alert(many), "more than five: the rest are counted")

shortlist.save({"a" * 40: {**jobs[0], "apply_url": "https://jobs.example.com/a/apply"}})
added, waiting = webapp.apply_from_phone(["a" * 40, "f" * 40])
ok(added == 1 and webapp.queue()[0]["url"] == "https://jobs.example.com/a/apply", "the phone's Apply queues the jobs it names (gone ones skipped)")
ok(webapp.apply_from_phone(["a" * 40])[0] == 0, "tapping Apply twice doesn't queue it twice")

import dashboard, watch
src = inspect.getsource(watch.check)
ok("notify.jobs_alert(good" in src and 'notify.send("New internship"' not in src, "the hourly check sends one alert, only for new good matches")
ok("notify.jobs_alert(new_good" in inspect.getsource(shortlist.refresh) and 'notify.send("Top list"' not in inspect.getsource(shortlist.refresh),
   "the daily search alerts only when it found new matches")
ok("notify.parse_action(body)" in inspect.getsource(dashboard.handle_action) and "actions_loop" in inspect.getsource(dashboard.main),
   "the dashboard listens for the phone's buttons and checks each one")
