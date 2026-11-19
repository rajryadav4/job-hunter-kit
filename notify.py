#!/usr/bin/env python3
"""
Notifications on this Mac (Notification Center) and on your phone (the free ntfy app, https://ntfy.sh).

    notify.send("Job Hunter", "Applied to 15 of 20", path="/")

Settings: [notify] in config.toml. Your phone gets alerts from a private topic: a long random name in .env
(JH_NTFY_TOPIC, made by the dashboard) that you subscribe to in the ntfy app (Phone panel on the dashboard).
Anyone who knows the topic name can read it, so alerts carry only job titles, companies, counts, resume file
names and dashboard links WITHOUT the secret key (your phone remembers the key after opening the link once).

    python notify.py "a test message"      sends a test to the Mac and your phone
"""
import json
import os
import re
import ssl
import subprocess
import sys
import tomllib
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PORT = int(os.environ.get("JH_PORT", "8787"))


def cfg():
    try:
        return tomllib.loads((ROOT / "config.toml").read_text()).get("notify", {})
    except Exception:
        return {}


def env(key):
    if os.environ.get(key):
        return os.environ[key]
    p = ROOT / ".env"
    if p.exists():
        for line in p.read_text().splitlines():
            if line.strip().startswith(key + "="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def link(path="/", with_key=False):
    """Dashboard link for your phone (Tailscale address), or this Mac's address when Tailscale isn't set up.
    with_key adds the secret key: only for showing on this Mac, never for sending through ntfy.
    The dashboard writes its Tailscale address to data/remote_url.txt once it's listening there."""
    try:
        origin = (ROOT / "data" / "remote_url.txt").read_text().strip()
    except Exception:
        origin = ""
    if not origin:
        return f"http://127.0.0.1:{PORT}{path}"
    key = env("JH_DASHBOARD_KEY") if with_key else ""
    if not key:
        return origin + path
    p, _, frag = path.partition("#")
    return f"{origin}{p}{'&' if '?' in p else '?'}key={key}" + (f"#{frag}" if frag else "")


def server():
    return (cfg().get("ntfy_server") or "https://ntfy.sh").rstrip("/")


def valid_topic(t):
    return bool(re.fullmatch(r"[A-Za-z0-9_-]{20,64}", t or ""))


def mac(title, text):
    """Notification Center banner (shown as Script Editor; allow it in System Settings → Notifications)."""
    script = f'display notification {json.dumps(text[:240])} with title {json.dumps(title)} sound name "Glass"'
    try:
        subprocess.run(["osascript", "-e", script], capture_output=True, timeout=15)
    except Exception:
        pass


def phone(text, title="Job Hunter", path=None, priority=3, tags=""):
    """(ok, message). Pushes to your ntfy topic. path: the dashboard page opened when you tap the alert."""
    topic = env("JH_NTFY_TOPIC")
    if not valid_topic(topic):
        return False, "Phone alerts aren't set up yet (Phone panel on the dashboard)"
    headers = {"Title": title.encode("ascii", "ignore").decode() or "Job Hunter", "Priority": str(priority)}
    if path:
        headers["Click"] = link(path)
    if tags:
        headers["Tags"] = tags
    body = text.encode()
    if len(body) > 4000:  # ntfy's limit for a message
        body = body[:3990].decode(errors="ignore").encode() + "…".encode()
    req = urllib.request.Request(f"{server()}/{topic}", data=body, headers=headers, method="POST")
    ctx = None
    if req.full_url.startswith("https"):
        try:
            import certifi
            ctx = ssl.create_default_context(cafile=certifi.where())
        except ImportError:
            ctx = ssl.create_default_context()
    try:
        with urllib.request.urlopen(req, timeout=20, context=ctx) as r:
            r.read()
        return True, "Sent. Check your phone."
    except urllib.error.HTTPError as e:
        return False, {429: "ntfy says too many alerts right now; try again in a minute"}.get(e.code, f"ntfy error {e.code}")
    except Exception as e:
        return False, f"Couldn't reach ntfy ({e})"


def send(title, text, path=None, priority=3, phone_too=True):
    """Mac banner + phone alert (each only if turned on in [notify]). Never raises."""
    if os.environ.get("JH_NO_NOTIFY") == "1":
        return
    c = cfg()
    try:
        if c.get("mac", True):
            mac(title, text)
        if phone_too and c.get("phone", True) and env("JH_NTFY_TOPIC"):
            ok, msg = phone(text, title, path, priority)
            if not ok:
                print(f"  (couldn't alert your phone: {msg})")
    except Exception as e:
        print(f"  (notification failed: {e})")


if __name__ == "__main__":
    text = " ".join(sys.argv[1:]) or "Test message from Job Hunter"
    mac("Job Hunter", text)
    print(phone(text)[1])
