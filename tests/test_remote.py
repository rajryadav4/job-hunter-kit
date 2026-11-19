import os
JH = os.environ.get("JH_TEST_DIR", os.getcwd())
os.chdir(JH)
import sys, json, threading, http.client
sys.path.insert(0, JH)
from datetime import datetime, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path
import dashboard as D
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)

key = D.dashboard_key()
ok(len(key) >= 30 and D.env_get("JH_DASHBOARD_KEY") == key, "secret key created and kept in .env")

def serve(remote):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), D.H)
    srv.remote = remote  # like the listener on the Tailscale address
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv.server_address[1]

phone, mac = serve(True), serve(False)

def req(port, method, path, body=None, cookie=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    h = {"X-Job-Hunter": "1", "Content-Type": "application/json"}
    if cookie:
        h["Cookie"] = cookie
    c.request(method, path, body=json.dumps(body) if body is not None else None, headers=h)
    r = c.getresponse()
    data = r.read()
    return r.status, dict(r.getheaders()), data

st, _, _ = req(phone, "GET", "/")
ok(st == 401, "phone without the key: refused")
st, _, _ = req(phone, "GET", "/?key=wrong")
ok(st == 401, "phone with a wrong key: refused")
st, h, _ = req(phone, "GET", f"/?key={key}")
ok(st == 302 and h.get("Location") == "/" and f"jh_key={key}" in h.get("Set-Cookie", "") and "HttpOnly" in h.get("Set-Cookie", ""),
   "phone link with the key: remembered in a cookie, key removed from the address")
jar = f"jh_key={key}"
st, _, body = req(phone, "GET", "/", cookie=jar)
ok(st == 200 and b"Job Hunter" in body, "phone with the cookie: dashboard opens")
st, _, body = req(phone, "GET", "/api/state", cookie=jar)
s = json.loads(body)
ok(st == 200 and s["phone"]["link"] is None, "the secret link is never shown over the phone connection")
st, _, _ = req(phone, "POST", "/api/run", {"task": "find"})
ok(st == 401, "phone without the key can't start anything")
st, _, body = req(phone, "GET", "/manifest.webmanifest", cookie=jar)
ok(st == 200 and key in json.loads(body)["start_url"], "home-screen app starts with the key (it has its own cookies)")
st, h, body = req(phone, "GET", "/icon.png?s=180")
ok(st == 200 and body[:4] == b"\x89PNG", "home-screen icon")
st, _, _ = req(mac, "GET", "/api/state")
ok(st == 200, "this Mac needs no key")

# entering a code
st, _, _ = req(mac, "POST", "/api/code", {"folder": "acme_1", "code": "AB12CD34"})
ok(st == 409, "a code when nothing is waiting: refused")
Path("data").mkdir(exist_ok=True)
Path("data/code_wait.json").write_text(json.dumps({"folder": "acme_1", "job": "Intern @ Acme", "company": "Acme",
    "until": (datetime.now() + timedelta(minutes=5)).isoformat(timespec="seconds"), "tries": 0, "note": ""}))
st, _, _ = req(phone, "POST", "/api/code", {"folder": "acme_1", "code": "<b>"}, cookie=jar)
ok(st == 400, "a code with odd characters: refused")
st, _, _ = req(phone, "POST", "/api/code", {"folder": "acme_1", "code": "ab12 cd34"}, cookie=jar)
got = json.loads(Path("data/code_in.json").read_text())
ok(st == 200 and got == {"folder": "acme_1", "code": "ab12cd34"}, "code typed on the phone handed to the waiting application")
ok(oct(Path("data/code_in.json").stat().st_mode)[-3:] == "600", "the code file is readable only by you")
st, _, body = req(mac, "POST", "/api/run", {"task": "finish", "folders": ["not_waiting"]})
ok(st == 400, "Finish for an application that isn't waiting for a code: refused")

# phone alerts (ntfy), against a fake ntfy server
import notify
from http.server import BaseHTTPRequestHandler
got = []
class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        got.append((self.path, dict(self.headers), self.rfile.read(int(self.headers["Content-Length"])).decode()))
        self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"{}")
fake = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
threading.Thread(target=fake.serve_forever, daemon=True).start()
D.set_config("notify", "ntfy_server", f"http://127.0.0.1:{fake.server_address[1]}")
s1 = json.loads(req(mac, "GET", "/api/state")[2])["phone"]
topic = s1["topic"]
ok(notify.valid_topic(topic) and len(topic) >= 30 and D.env_get("JH_NTFY_TOPIC") == topic, "a long random ntfy topic is made and kept in .env")
Path("data/remote_url.txt").write_text("http://100.101.102.103:8787")   # as if Tailscale were connected
st, _, body = req(mac, "POST", "/api/phone/test")
path, headers, text = got[-1]
ok(st == 200 and path == f"/{topic}" and "Phone alerts work" in text, "Send a test pushes to your topic")
ok(headers.get("Click") == "http://100.101.102.103:8787/" and key not in json.dumps(headers) + text,
   "tapping the alert opens the dashboard, and the secret key is never sent to ntfy")
os.environ["JH_NO_NOTIFY"] = ""
D.set_config("notify", "phone", True); D.set_config("notify", "mac", False)  # no banner on your real Mac
notify.send("Code needed", "Type the code from your Acme email on the dashboard.", path="/#codes", priority=5)
path, headers, text = got[-1]
ok(headers.get("Priority") == "5" and headers.get("Click") == "http://100.101.102.103:8787/#codes", "code alerts are urgent and open the code box")
st, _, _ = req(mac, "POST", "/api/phone/newtopic")
ok(D.env_get("JH_NTFY_TOPIC") != topic and notify.valid_topic(D.env_get("JH_NTFY_TOPIC")), "New topic name makes a fresh one")
sent, _ = notify.phone("x" * 9000)
ok(sent and len(got[-1][2].encode()) <= 4000, "long messages are cut to ntfy's limit")

# a run whose process is gone (the dashboard restarted, a crash) is reported, and Run it again is offered
import subprocess, progress
proc = subprocess.Popen(["sleep", "30"])
progress.start_run("dashboard: Apply to your jobs", pid=proc.pid)
D.check_run()
ok(progress.load()["status"] == "running", "a run whose process is alive is left alone")
proc.kill(); proc.wait()
D.check_run()
r = progress.load()
ok(r["status"] == "error" and r.get("interrupted"), "a run whose process is gone is marked as stopped before it finished")
st, _, _ = req(mac, "POST", "/api/rerun")
ok(st == 400, "Run it again with nothing started before: explained")
