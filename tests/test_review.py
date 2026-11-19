import os
JH = os.environ.get("JH_TEST_DIR", os.getcwd())
os.chdir(JH)
import json, sys, threading, time, http.client
from http.server import ThreadingHTTPServer
from pathlib import Path
sys.path.insert(0, JH)
import auto_apply as AA
import memory
import progress
from playwright.sync_api import sync_playwright
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)

# the count of applications you've checked
AA.REVIEWS.unlink(missing_ok=True)
ok(AA.reviews_done() == 0, "no applications checked yet")
AA.count_review(); AA.count_review()
ok(AA.reviews_done() == 2, "each one you check is counted")


class FakeLive:
    def snap(self, *a, **k):
        pass


FORM = """<form id=f onsubmit="event.preventDefault(); window.sent = {why: document.getElementById('why').value,
  yrs: document.getElementById('yrs').value, fw: [...document.querySelectorAll('input[name=fw]:checked')].map(x => x.value)};
  document.body.innerHTML = '<h1>Thank you for applying!</h1>';">
<label for=why>Why do you want this internship?</label><textarea id=why>Claude's first draft</textarea>
<label for=yrs>Years of Python</label><select id=yrs><option value="">Select</option><option>1</option><option>2</option><option>3+</option></select>
<fieldset><legend>Frameworks you've used</legend>
  <label><input type=radio name=fw value=react>React</label><label><input type=radio name=fw value=django>Django</label></fieldset>
<button type=submit>Submit application</button></form>"""

with sync_playwright() as p:
    b = p.chromium.launch()
    ctx = b.new_context()
    pg = ctx.new_page()
    pg.set_default_timeout(3000)
    pg.set_content(FORM)
    ok(AA.answer_on_page(pg, "Years of Python", "2") and pg.eval_on_selector("#yrs", "e => e.value") == "2", "an answer goes into a dropdown by its question")
    ok(AA.answer_on_page(pg, "Frameworks you've used", "Django") and pg.is_checked("input[value=django]"), "...and into a radio question")
    ok(not AA.answer_on_page(pg, "A question that isn't there", "x"), "a question not on the page: reported, nothing changed")

    # "Looks good, send it" for an application open in the browser: your changes go in, then it's submitted
    pg.set_content(FORM)
    Path("applications/acme_1").mkdir(parents=True, exist_ok=True)
    sent = []
    parked = {"acme_1": {"folder": "acme_1", "job": "Intern @ Acme", "why": "check the 1 answer Claude wrote", "code": False,
                         "review": True, "note": "", "seen_ok_before": False, "page": pg, "j": {"company": "Acme"}, "log": None}}
    AA.PARKED_IN.write_text(json.dumps({"folder": "acme_1", "action": "send",
                                        "edits": {"Why do you want this internship?": "Because I build data pipelines."}}))
    got = {}

    def record(pg_, f, j, log, confirmed=None):
        sent.append((f.name, confirmed))
        got.update(pg_.evaluate("window.sent"))  # what the form sent (the tab is closed right after)
    AA.tend_parked(parked, FakeLive(), record)
    ok(sent == [("acme_1", True)], f"it's submitted and recorded as sent ({sent})")
    ok(got.get("why") == "Because I build data pipelines.", "with your changed answer in the form")
    ok("acme_1" not in parked, "and it's no longer waiting")
    b.close()

# the dashboard: you check the answers, they're learned as yours, the open tab is told to send it
import dashboard as D
srv = ThreadingHTTPServer(("127.0.0.1", 0), D.H)
srv.remote = False
threading.Thread(target=srv.serve_forever, daemon=True).start()
port = srv.server_address[1]


def req(method, path, body=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    c.request(method, path, body=json.dumps(body) if body is not None else None,
              headers={"X-Job-Hunter": "1", "Content-Type": "application/json"})
    r = c.getresponse()
    return r.status, json.loads(r.read() or b"{}")


f = Path("applications/globex_1")
f.mkdir(parents=True, exist_ok=True)
(f / "job.json").write_text(json.dumps({"company": "Globex", "title": "Data Intern", "url": "https://x/1"}))
(f / "needs_you.flag").write_text("check the 2 answers Claude wrote")
(f / "claude_review.json").write_text(json.dumps({"job": "Data Intern @ Globex", "answers": [
    {"q": "Years of Python", "a": "2"}, {"q": "Tell us about a project you led", "a": "A first draft"}]}))
progress.start_run("test")  # an application open in the browser counts while its run is going
Path("data/parked.json").write_text(json.dumps([{"folder": "globex_1", "job": "Data Intern @ Globex", "why": "check", "review": True}]))
memory.LEARNED.unlink(missing_ok=True)
before = AA.reviews_done()
st, r = req("POST", "/api/review", {"folder": "globex_1", "action": "send", "answers": [
    {"q": "Years of Python", "a": "2"}, {"q": "Tell us about a project you led", "a": "I led my team's Demo Project build."},
    {"q": "A question that wasn't asked", "a": "sneaky"}]})
ok(st == 200 and r["ok"], f"Looks good, send it: accepted ({r})")
pin = json.loads(Path("data/parked_in.json").read_text())
ok(pin == {"folder": "globex_1", "action": "send", "edits": {"Tell us about a project you led": "I led my team's Demo Project build."}},
   "the open tab gets only what you changed")
L = {e["q"]: e["a"] for e in memory.load()}
ok(L.get("Tell us about a project you led") == "I led my team's Demo Project build." and L.get("Years of Python") == "2",
   "what you sent is learned as your own answer")
ok("A question that wasn't asked" not in L, "only the questions Claude answered for this job are taken")
ok(AA.reviews_done() == before + 1, "it counts toward your first applications to check")
rev = json.loads((f / "claude_review.json").read_text())
ok(rev.get("approved"), "the check is marked done (the card leaves the dashboard)")
st, r = req("POST", "/api/review", {"folder": "../../etc", "action": "send", "answers": []})
ok(st == 404, "a folder outside applications/ is refused")

g = Path("applications/initech_1")
g.mkdir(parents=True, exist_ok=True)
(g / "claude_review.json").write_text(json.dumps({"answers": [{"q": "Q", "a": "A"}]}))
st, r = req("POST", "/api/review", {"folder": "initech_1", "action": "skip"})
ok(st == 200 and (g / "skipped.flag").exists(), "Skip: the job is skipped")
progress.end_run("ok")
srv.shutdown()
