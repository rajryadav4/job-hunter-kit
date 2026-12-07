import os
JH = os.environ.get("JH_TEST_DIR", os.getcwd())
os.chdir(JH)
import sys, re, json, threading, http.client
sys.path.insert(0, JH)
from pathlib import Path
from http.server import ThreadingHTTPServer
import dashboard as D
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)

html = Path("app.html").read_text()
css = "\n".join(re.findall(r"<style>(.*?)</style>", html, re.S))
js = re.findall(r"<script>(.*?)</script>", html, re.S)[-1]

for name in ("activity", "settings"):
    ok(f'data-route="{name}"' in html, f"the header links to #{name} (data-route)")
    ok(f'data-view="{name}"' in html, f"app.html has the {name} screen (data-view)")
    ok(f'href="#{name}"' in html, f"the {name} link stays on the new page")

body = js.split("function route()")[1][:800]
m = re.search(r"\[([^\]]*)\]\.includes\(view\)", body)
views = re.findall(r'"(\w+)"', m.group(1)) if m else []
ok({"dashboard", "jobs", "find", "auto", "tracker", "network", "profile", "activity", "settings"} <= set(views),
   f"route() knows every screen ({', '.join(views)})")
ok("renderActivity" in js and "renderSettings" in js and "renderSent" in js, "Activity, Settings and the sent list have render functions")
ok("viewTimers.forEach(clearInterval)" in js and "poll(refreshProgress" in js, "live screens refresh on a timer only while they're open")

ok("/classic" not in html, "nothing in app.html sends you to the old page")
ok(not Path("dashboard.html").exists(), "the old page is gone")

OLD_PAGE_API = [
    "/api/state", "/api/progress", "/api/live", "/api/live.jpg", "/api/log", "/api/steps", "/api/list", "/api/list/remove",
    "/api/list/schedule", "/api/watch", "/api/approval", "/api/applied", "/api/applied.csv", "/api/applied.xlsx", "/api/formats",
    "/api/handover", "/api/learned", "/api/learned/forget", "/api/helper", "/api/run", "/api/stop", "/api/rerun", "/api/settings",
    "/api/code", "/api/skip", "/api/chrome", "/api/parked", "/api/review", "/api/handoff", "/api/import", "/api/plan", "/api/tonight",
    "/api/tonight/clear", "/api/upload", "/api/teach", "/api/answers/set", "/api/response", "/api/followup", "/api/phone/test",
    "/api/phone/newtopic", "/api/apikey", "/api/apikey/test", "/api/schedule",
]
missing = [p for p in OLD_PAGE_API if not re.search(re.escape(p) + r"(?![\w/.])", html)]
ok(not missing, f"every API the old page used is used by app.html ({len(OLD_PAGE_API)} paths; missing: {missing})")

ACTIVITY_IDS = ["run", "codes", "handoff", "approval", "needs", "import", "results", "feed", "skipped", "list"]
SETTINGS_IDS = ["applying", "formats", "listset", "phone", "helper", "learned", "schedule"]
act = html.split('<section data-view="activity"')[1].split('<section data-view="settings"')[0]
sett = html.split('<section data-view="settings"')[1].split("</main>")[0]
ok(all(f'id="{i}"' in act for i in ACTIVITY_IDS), "Activity has every older live panel (codes, your turn, OK, needs you, import, results, feed, list)")
ok(all(f'id="{i}"' in sett for i in SETTINGS_IDS), "Settings has every older settings panel (applying, formats, list, phone, helper, learned, schedule)")
ok('data-tv="sent"' in html and 'id="sentTable"' in html and "/api/followup" in html, "the tracker keeps the sent list, follow-ups and responses")

keys = set(re.findall(r'data-set(?:seg)?="([\w.]+)"', html)) | {"auto_apply.mode"}
old = {"auto_apply.mode", "search.top_n_to_tailor", "selection.until_sent", "selection.count_only_automatic", "selection.proven_sites_first",
       "approval.mode", "approval.batch_size", "tracker.follow_up_days", "tracker.excel", "tracker.handover", "selection.max_tailored",
       "auto_apply.max_submits_per_day", "search.min_fit_to_apply", "search.min_ats_to_apply", "search.max_age_days", "search.available_from",
       "resume_formats.choose", "resume_formats.coop_format", "resume_formats.trial_runs", "profile.tailor_model", "list.min_fit", "list.size",
       "list.per_day", "list.times", "watch.on_new", "list.prepare_ahead", "list.rate_model", "remote.stay_awake_on_battery", "notify.phone",
       "notify.mac", "notify.progress_every", "notify.morning_report", "assistant.enabled", "assistant.model", "assistant.max_steps_per_job",
       "auto_apply.answer_optional_questions"}
ok(old <= keys and keys <= set(D.SETTINGS), f"every setting the old page had is on Settings, all known to the server (missing: {sorted(old - keys)})")

legacy = js.split("const LEGACY")[1].split("};")[0]
ok(all(f"{h}:" in legacy for h in ("codes", "handoff", "approvalPanel", "needsPanel", "appsPanel", "resultPanel", "trackerPanel",
                                     "formatsPanel", "listPanel")), "links in phone alerts (/#codes, /#needsPanel...) open the right new screen")

posts = [m.start() for m in re.finditer(r'method:\s*"POST"', js)]
ok(posts and all("X-Job-Hunter" in js[p:p + 200] for p in posts) and '"X-Job-Hunter": "1"' in js.split("const post =")[1][:300],
   "every POST sends the dashboard's header (post() and the raw uploads)")

code_tags = re.findall(r"<input[^>]*one-time-code[^>]*>", html)
ok(len(code_tags) >= 2 and all('autocapitalize="off"' in t for t in code_tags), "both emailed-code boxes keep the code as typed")

ok("data-theme-v" not in html and "data-theme" not in html and "jh-theme" not in html and "setTheme" not in html,
   "no Day / Auto / Night switch: always the day look")
ok("prefers-color-scheme" not in html and ":root[data-theme" not in css, "no dark-mode CSS")

def gray_hex(h):
    h = h[1:]
    parts = [h[i] * 2 for i in range(3)] if len(h) == 3 else [h[0:2], h[2:4], h[4:6]]
    return len(set(p.lower() for p in parts)) == 1

tints = dict(re.findall(r"--(tint-\d):\s*(#[0-9a-fA-F]{6})", css))
plain = re.sub(r"--tint-\d:\s*#[0-9a-fA-F]{6};?", "", css)
hexes = re.findall(r"#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b", plain)
ok(hexes and all(gray_hex(h) for h in hexes), f"outside the soft tints, the CSS uses only black, white and grays ({sorted({h for h in hexes if not gray_hex(h)})})")
js_hexes = re.findall(r"#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b", js)
ok(all(gray_hex(h) for h in js_hexes), f"colors set from the script are grays or tints ({sorted({h for h in js_hexes if not gray_hex(h)})})")
rgbs = re.findall(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)", html)
ok(all(r == g == b for r, g, b in rgbs), "rgb() and rgba() colors are grays")
ok("hsl(" not in html and "color-mix(" not in html, "no other color functions")
tokens = dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})", css))
ok(tokens.get("primary") == "#000000" and tokens.get("primary-ink") == "#ffffff", "primary buttons: black with white text")

def lum(h):
    c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]

def contrast(a, b):
    la, lb = sorted([lum(a), lum(b)], reverse=True)
    return (la + 0.05) / (lb + 0.05)

pairs = [("ink", "page"), ("ink-2", "page"), ("muted", "page"), ("muted", "soft"), ("muted", "card-top"), ("gray", "gray-bg"),
         ("info", "info-bg"), ("primary-ink", "primary")]
low = [(a, b, round(contrast(tokens[a], tokens[b]), 1)) for a, b in pairs if contrast(tokens[a], tokens[b]) < 4.5]
ok(all(a in tokens and b in tokens for a, b in pairs) and not low, f"text colors pass WCAG AA contrast (4.5:1) {low}")
marks = {k: re.search(r"\.s-" + k + r"::before\{content:\"([^\"]*)\"", css) for k in ("ok", "warn", "bad", "info", "gray")}
ok(all(marks.values()) and len({m.group(1) for m in marks.values()}) == 5, "status pills differ by their mark, not by color")

def serve(remote):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), D.H)
    srv.remote = remote
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv.server_address[1]

def req(port, method, path, headers=None, body=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    c.request(method, path, body=body, headers=headers or {})
    r = c.getresponse()
    return r.status, dict(r.getheaders()), r.read()

mac, phone = serve(False), serve(True)
st, h, data = req(mac, "GET", "/classic")
ok(st == 302 and h.get("Location") == "/#activity" and not data, f"/classic redirects to /#activity ({st} {h.get('Location')})")
st, h, _ = req(mac, "GET", "/classic?x=1")
ok(st == 302 and h.get("Location") == "/#activity", "/classic with anything after it redirects too")
st, _, data = req(mac, "GET", "/")
ok(st == 200 and b'data-view="activity"' in data and b'data-view="settings"' in data, "/ serves the page with Activity and Settings")
st, _, _ = req(phone, "GET", "/classic")
ok(st == 401, "over Tailscale, /classic still needs the secret key")
key = D.dashboard_key()
st, h, _ = req(phone, "GET", "/classic", {"Cookie": f"jh_key={key}"})
ok(st == 302 and h.get("Location") == "/#activity", "with the key, the phone is sent to Activity too")
st, _, _ = req(mac, "POST", "/api/stop", {"Content-Type": "application/json"}, "{}")
ok(st == 403, "a POST without the X-Job-Hunter header is still refused")
st, _, data = req(mac, "POST", "/api/stop", {"Content-Type": "application/json", "X-Job-Hunter": "1"}, "{}")
ok(st == 200 and "ok" in json.loads(data), "the same POST with the header works")

ok(len(tints) == 8 and all(lum(h) > 0.8 for h in tints.values()), f"eight soft pastel tints, all light ({tints})")
ok(all(contrast(h, "#111111") >= 7 for h in tints.values()), "black text on every tint stays easy to read")
ok("pastel(typeof i === \"number\"" in js and ".map(jobCard)" in js, "each job card takes the next tint, so neighbours differ")
ok("--tint-" in css.split(".addcard .top{")[1][:120], "the Add your own link card has its own soft colour")
ok(all(e in html for e in ("🏠", "💼", "🔎", "⚡", "📊", "🤝", "👤", "⏱️", "⚙️")), "every tab has its emoji")
ok(all('class="em" aria-hidden="true"' in a for a in re.findall(r'<a href="#\w+" data-route="\w+">.*?</a>', html)), "tab emojis are hidden from screen readers")

import shutil, subprocess, tempfile
node = shutil.which("node") or next((p for p in ("/opt/homebrew/bin/node", "/usr/local/bin/node") if os.path.exists(p)), None)
if node:
    scripts = re.findall(r"<script>(.*?)</script>", html, re.S)
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as fh:
        fh.write("\n;\n".join(scripts))
    r = subprocess.run([node, "--check", fh.name], capture_output=True, text=True)
    ok(r.returncode == 0, f"the page's script has no syntax errors {r.stderr.strip()[:200]}")

ok(all(f'data-atab="{t}"' in html for t in ("now", "add", "history", "list")) and all(f'data-agroup="{t}"' in html for t in ("now", "add", "history", "list")),
   "Activity is split into section tabs: Now, Add jobs, History, Top list")
ok("function setAtab" in html and "ATAB_OF[sub]" in html, "a link to a section (#activity/import) opens its tab")
ok("overflow:visible;flex-wrap:nowrap" in css and "@media (max-width:1520px){header .em{display:none}}" in css and "overflow-x:auto;scrollbar-width:none;min-width:0;margin:0 auto" not in css,
   "the top bar is one line on a laptop: every link visible, never a scrolling tab strip")
