import os
JH = os.environ.get("JH_TEST_DIR", os.getcwd())
os.chdir(JH)
import subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, JH)
import platforms, shortlist, watch
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)

# ---- Linux server: the schedules become systemd user timers (written to a temp folder; systemctl is never called)
calls = []
platforms.UNITS = Path(tempfile.mkdtemp()) / "systemd" / "user"
platforms._systemctl = lambda *a: (calls.append(a), subprocess.CompletedProcess(a, 0, "", ""))[1]
platforms.LINUX, platforms.MAC, platforms.WINDOWS = True, False, False
msg = shortlist.install()
apply_t = (platforms.UNITS / "jobhunter-list-apply.timer").read_text()
apply_s = (platforms.UNITS / "jobhunter-list-apply.service").read_text()
st = shortlist.settings()
ok(all(f"OnCalendar=*-*-* {t}:00" in apply_t for t in st["times"]) and "Persistent=true" in apply_t,
   f"apply times: one OnCalendar per time, caught up after a reboot ({msg})")
ok("run_list.sh slot" in apply_s and "EnvironmentFile=-" in apply_s and "list.log" in apply_s, "the apply service runs run_list.sh slot with .env")
ok(f"OnCalendar=*-*-* {st['refresh_at']}:00" in (platforms.UNITS / "jobhunter-list-refresh.timer").read_text(), "the daily refresh timer")
ok(("enable", "--now", "jobhunter-list-apply.timer") in calls and shortlist.installed(), "timers enabled, and the dashboard sees them as on")
watch.install()
wt = (platforms.UNITS / "jobhunter-watch.timer").read_text()
ok(f"OnUnitActiveSec={watch.settings()['every_minutes']}min" in wt and watch.installed(), "the new-internship check: every N minutes")
shortlist.remove(); watch.remove()
ok(not shortlist.installed() and not watch.installed() and not list(platforms.UNITS.glob("jobhunter-*")), "Turn off removes the timers")
ok(platforms.linux_dashboard_service() and "Restart=always" in (platforms.UNITS / "jobhunter-dashboard.service").read_text(),
   "the dashboard runs as an always-on service")

# ---- the deploy scripts are valid shell and never push secrets through git
for f in ("deploy/setup_server.sh", "deploy/push_data.sh"):
    r = subprocess.run(["bash", "-n", f], capture_output=True, text=True)
    ok(r.returncode == 0, f"{f} is valid bash")
push = Path("deploy/push_data.sh").read_text()
ok("answers.toml .env" in push and "git push" not in push and "browser-profile/" in push,
   "push_data copies the personal files over ssh only, and leaves the browser profile behind")
ok("shortlist.py --remove" in push, "push_data refuses while the Mac still has apply schedules (only one machine applies)")
