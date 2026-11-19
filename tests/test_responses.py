import os
JH = os.environ.get("JH_TEST_DIR", os.getcwd())
os.chdir(JH)
import json, sys, threading, http.client
from http.server import ThreadingHTTPServer
from pathlib import Path
sys.path.insert(0, JH)
import ledger
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)

ledger.LEDGER.unlink(missing_ok=True)
for i, (src, fit, fmt) in enumerate([("Greenhouse", 9, "Jake's"), ("Greenhouse", 8, "Jake's"), ("GitHub SimplifyJobs", 6, "Trevor"),
                                     ("Ashby", 4, "Jake's"), ("Lever", None, "Trevor")]):
    Path(f"applications/a{i}").mkdir(parents=True, exist_ok=True)
    ledger.record(Path(f"applications/a{i}"), {"company": f"Co{i}", "title": "SWE Intern", "url": f"https://x/{i}", "source": src},
                  {"fit": fit, "format": fmt})
keys = [e["key"] for e in ledger.load()]
ledger.set_response(keys[0], "interview")
ledger.set_response(keys[1], "rejected")
ledger.set_response(keys[2], "offer")
ledger.set_response(keys[3], "no_reply")
E = {e["key"]: e for e in ledger.load()}
ok(E[keys[0]]["response"] == "interview" and E[keys[0]].get("response_at"), "a response is saved with its date")
ok(ledger.set_response("nobody|nothing", "offer") is None, "an application that isn't in the record: nothing changes")
try:
    ledger.set_response(keys[0], "ghosted"); bad = False
except ValueError:
    bad = True
ok(bad, "only Interview / Offer / Rejected / No reply")
ledger.set_response(keys[3], "")
ok("response" not in {e["key"]: e for e in ledger.load()}[keys[3]], "a response can be cleared")

R = ledger.response_stats()
ok(R["totals"] == {"interview": 1, "offer": 1, "rejected": 1, "no_reply": 0, "waiting": 2}, f"totals ({R['totals']})")
site = {g["name"]: g for g in R["by"]["Job site"]}
ok(site["Greenhouse"] == {"name": "Greenhouse", "sent": 2, "replies": 2, "interviews": 1}, "by job site: sent, replies, interviews")
ok("GitHub lists" in site and site["GitHub lists"]["interviews"] == 1, "the GitHub lists count as one source")
fit = {g["name"]: g for g in R["by"]["Fit"]}
ok(fit["8-10"]["sent"] == 2 and fit["6-7"]["interviews"] == 1 and "not rated" in fit, "by fit band")
fmt = {g["name"]: g for g in R["by"]["Resume format"]}
ok(fmt["Trevor"]["interviews"] == 1 and fmt["Jake's"]["replies"] == 2, "by resume format")

import dashboard as D
srv = ThreadingHTTPServer(("127.0.0.1", 0), D.H)
srv.remote = False
threading.Thread(target=srv.serve_forever, daemon=True).start()


def req(method, path, body=None):
    c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
    c.request(method, path, body=json.dumps(body) if body is not None else None, headers={"X-Job-Hunter": "1", "Content-Type": "application/json"})
    r = c.getresponse()
    return r.status, r.read()


st, _ = req("POST", "/api/response", {"key": keys[4], "response": "interview"})
ok(st == 200 and {e["key"]: e for e in ledger.load()}[keys[4]]["response"] == "interview", "the dashboard saves a response")
st, body = req("GET", "/api/applied")
ok(json.loads(body)["responses"]["totals"]["interview"] == 2, "the dashboard gets the summary")
st, body = req("GET", "/api/applied.csv")
ok(b"response" in body.splitlines()[0] and b"interview" in body, "the CSV has the responses")
srv.shutdown()
