#!/usr/bin/env python3
"""
Notifications on this Mac (Notification Center) and on your phone (the free ntfy app, https://ntfy.sh).

    notify.send("Job Hunter", "Applied to 15 of 20", path="/")

Settings: [notify] in config.toml. Your phone gets alerts from a private topic: a long random name in .env
(JH_NTFY_TOPIC, made by the dashboard) that you subscribe to in the ntfy app (Phone panel on the dashboard).
Anyone who knows the topic name can read it, so alerts carry only job titles, companies, counts, resume file
names and dashboard links WITHOUT the secret key (your phone remembers the key after opening the link once).

    python notify.py "a test message"      sends a test to the Mac and your phone

New-job alerts (jobs_alert) carry each job's title, company, place, pay, what the posting says about sponsorship, how
long ago it was posted and its score, with buttons that work anywhere (no Tailscale): "Open best posting" opens the
employer's page, and "Apply to these" posts a signed request to a second topic (JH_NTFY_TOPIC + "-do") that the
dashboard on this Mac listens to (dashboard.actions_loop); it queues those jobs like your own Apply taps. The request
is signed with the dashboard's secret key (JH_DASHBOARD_KEY), so someone who only knows the topic can't use it.
"""
import hashlib
import hmac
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


def phone(text, title="Job Hunter", path=None, priority=3, tags="", actions=None, markdown=False, click=None):
    """(ok, message). Pushes to your ntfy topic. path: the dashboard page opened when you tap the alert (click: any
    other link). actions: ntfy buttons, e.g. [("view", "Open posting", url)] or [("http", "Apply", url, body)].
    markdown: the text uses **bold** and lists."""
    topic = env("JH_NTFY_TOPIC")
    if not valid_topic(topic):
        return False, "Phone alerts aren't set up yet (Phone panel on the dashboard)"
    headers = {"Title": title.encode("ascii", "ignore").decode() or "Job Hunter", "Priority": str(priority)}
    if click or path:
        headers["Click"] = click or link(path)
    if tags:
        headers["Tags"] = tags
    if markdown:
        headers["Markdown"] = "yes"
    if actions:
        headers["Actions"] = action_header(actions)
    body = text.encode()
    if len(body) > 4000:  # ntfy's limit for a message
        body = body[:3990].decode(errors="ignore").encode() + "…".encode()
    req = urllib.request.Request(f"{server()}/{topic}", data=body, headers=headers, method="POST")
    ctx = ssl_context() if req.full_url.startswith("https") else None
    try:
        with urllib.request.urlopen(req, timeout=20, context=ctx) as r:
            r.read()
        return True, "Sent. Check your phone."
    except urllib.error.HTTPError as e:
        return False, {429: "ntfy says too many alerts right now; try again in a minute"}.get(e.code, f"ntfy error {e.code}")
    except Exception as e:
        return False, f"Couldn't reach ntfy ({e})"


def ssl_context():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def _ascii(s):
    return re.sub(r"[,;=]", " ", str(s)).encode("ascii", "ignore").decode().strip()


def action_header(actions):
    """ntfy's Actions header (at most 3 buttons; labels plain ASCII), in ntfy's JSON form: the simple
    "view, label, url" form breaks on commas, and an Apply button's body lists job ids with commas."""
    out = []
    for a in actions[:3]:
        if a[0] == "view":
            out.append({"action": "view", "label": _ascii(a[1]), "url": a[2], "clear": True})
        elif a[0] == "http":
            out.append({"action": "http", "label": _ascii(a[1]), "url": a[2], "method": "POST", "body": a[3], "clear": True})
    return json.dumps(out)


def action_topic():
    """The topic the phone's buttons post to and the dashboard listens to."""
    t = env("JH_NTFY_TOPIC")
    return f"{t}-do" if valid_topic(t) else ""


def sign(command):
    key = env("JH_DASHBOARD_KEY")
    return hmac.new(key.encode(), command.encode(), hashlib.sha256).hexdigest()[:32] if key else ""


def parse_action(body):
    """A button's request -> (command, [job ids]) when its signature is right, else None.
    Format: "apply <id>,<id>... <signature>"."""
    parts = (body or "").strip().split()
    if len(parts) != 3 or parts[0] != "apply" or not env("JH_DASHBOARD_KEY"):
        return None
    cmd = f"{parts[0]} {parts[1]}"
    if not hmac.compare_digest(sign(cmd), parts[2]):
        return None
    ids = [x for x in parts[1].split(",") if re.fullmatch(r"[0-9a-f]{40}", x)]
    return ("apply", ids) if ids else None


def job_line(j, hours_old=None):
    """One job in an alert: score, title, company, place, pay, CPT/OPT, how long ago (no personal details)."""
    import fetch_jobs
    f = fetch_jobs.work_facts(j)
    bits = [f"📍 {j.get('location') or 'place not listed'}"]
    if f["pay"] != "Not mentioned":
        bits.append("💵 " + re.sub(r"^Paid \((.*)\)$", r"\1", f["pay"]))
    bits.append("🎓 CPT/OPT: " + {"Accepted": "accepted ✅", "Not accepted": "not accepted ❌"}.get(
        f["cpt_opt"], "unclear ⚠️" if f["cpt_opt"].startswith("Unclear") else "not mentioned"))
    if hours_old is not None:
        bits.append(f"⏱ {'just posted' if hours_old < 1 else f'{hours_old:.0f} h ago'}")
    fit = j.get("fit")
    return (f"⭐ {fit:g}/10 · " if isinstance(fit, (int, float)) else "") + f"**{j.get('title', '')}** at {j.get('company', '')}\n" + " · ".join(bits)


def jobs_alert(jobs, hours_old=None, note="", show=5):
    """One alert for a batch of new jobs (best first), or nothing when there are none. Returns the text sent."""
    if not jobs:
        return ""
    jobs = sorted(jobs, key=lambda j: -(j.get("fit") or 0))
    n = len(jobs)
    lines = [job_line(j, hours_old(j) if hours_old else None) for j in jobs[:show]]
    text = "\n\n".join(lines) + (f"\n\n…and {n - show} more on the New jobs tab" if n > show else "") + (f"\n\n{note}" if note else "")
    title = f"{n} new job{'s' if n > 1 else ''} for you" + (f" (best {jobs[0]['fit']:g}/10)" if isinstance(jobs[0].get("fit"), (int, float)) else "")
    actions = [("view", "Open best posting", jobs[0].get("url") or link("/#new"))]
    ids = [j["id"] for j in jobs[:10] if re.fullmatch(r"[0-9a-f]{40}", j.get("id", ""))]
    if ids and action_topic() and env("JH_DASHBOARD_KEY"):
        cmd = "apply " + ",".join(ids)
        actions.append(("http", f"Apply to {'it' if len(ids) == 1 else f'these {len(ids)}'}", f"{server()}/{action_topic()}", f"{cmd} {sign(cmd)}"))
    actions.append(("view", "Open New jobs", link("/#new")))
    send(title, text, path="/#new", priority=4, actions=actions, markdown=True)
    return text


def send(title, text, path=None, priority=3, phone_too=True, actions=None, markdown=False):
    """Mac banner + phone alert (each only if turned on in [notify]). Never raises."""
    if os.environ.get("JH_NO_NOTIFY") == "1":
        return
    c = cfg()
    try:
        if c.get("mac", True):
            mac(title, re.sub(r"\*\*", "", text))
        if phone_too and c.get("phone", True) and env("JH_NTFY_TOPIC"):
            ok, msg = phone(text, title, path, priority, actions=actions, markdown=markdown)
            if not ok:
                print(f"  (couldn't alert your phone: {msg})")
    except Exception as e:
        print(f"  (notification failed: {e})")


if __name__ == "__main__":
    text = " ".join(sys.argv[1:]) or "Test message from Job Hunter"
    mac("Job Hunter", text)
    print(phone(text)[1])
