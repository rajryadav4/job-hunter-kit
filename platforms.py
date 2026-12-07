"""The few things that differ between macOS, Windows and Linux: finding the Claude Code command, opening a file or a
link in Chrome, and the daily schedule. Job Hunter was built on a Mac (launchd, Notification Center); on Windows the
schedule uses Task Scheduler (schtasks) and alerts go to the phone (ntfy) only. On a Linux server (deploy/) the schedule
and the always-on dashboard are systemd user units (timers), and alerts go to the phone (ntfy) only."""
import shutil
import subprocess
import sys
from pathlib import Path

MAC, WINDOWS = sys.platform == "darwin", sys.platform == "win32"
LINUX = sys.platform.startswith("linux")


def claude():
    """The Claude Code command: its full path when it's found (on Windows that's claude.cmd, which subprocess can't
    find by the bare name), else "claude"."""
    found = shutil.which("claude")
    if not found and not WINDOWS:  # a scheduled job's bare PATH: Claude Code's own installer puts it here
        local = Path.home() / ".local" / "bin" / "claude"
        found = str(local) if local.exists() else None
    return found or "claude"


def open_path(path):
    """Open a file (a report, the Excel tracker) with the computer's default app."""
    cmd = ["open", str(path)] if MAC else ["cmd", "/c", "start", "", str(path)] if WINDOWS else ["xdg-open", str(path)]
    try:
        return subprocess.run(cmd, capture_output=True, timeout=20).returncode == 0
    except Exception:
        return False


def open_in_chrome(link):
    """Open a link in Google Chrome (the extension fills the form there). True if Chrome started."""
    if MAC:
        cmd = ["open", "-a", "Google Chrome", link]
    elif WINDOWS:
        cmd = ["cmd", "/c", "start", "", "chrome", link]
    else:
        exe = shutil.which("google-chrome") or shutil.which("google-chrome-stable") or shutil.which("chromium")
        if not exe:
            return False
        cmd = [exe, link]
    try:
        return subprocess.run(cmd, capture_output=True, timeout=20).returncode == 0
    except Exception:
        return False


# ---------------------------------------------------------------- Windows Task Scheduler

TASK_FOLDER = "JobHunter"


def _schtasks(*args):
    return subprocess.run(["schtasks", *args], capture_output=True, text=True, timeout=30)


def win_install(jobs):
    """jobs: [(name, [python args], ["HH:MM", ...])]. One daily task per time, in Task Scheduler's JobHunter folder.
    Returns the names created."""
    made = []
    root = Path(__file__).resolve().parent
    for name, args, times in jobs:
        win_remove(name)
        for i, t in enumerate(times):
            tn = f"{TASK_FOLDER}\\{name}-{i}"
            tr = f'"{sys.executable}" "{root / args[0]}" ' + " ".join(args[1:])
            r = _schtasks("/Create", "/F", "/SC", "DAILY", "/ST", t, "/TN", tn, "/TR", tr)
            if r.returncode == 0:
                made.append(tn)
    return made


def win_remove(name):
    for i in range(24):
        if _schtasks("/Delete", "/F", "/TN", f"{TASK_FOLDER}\\{name}-{i}").returncode:
            break


def win_installed(name):
    return _schtasks("/Query", "/TN", f"{TASK_FOLDER}\\{name}-0").returncode == 0


def win_dashboard_at_logon():
    """Start the dashboard (no console window) every time you log on to Windows."""
    root = Path(__file__).resolve().parent
    pyw = Path(sys.executable).with_name("pythonw.exe")
    exe = pyw if pyw.exists() else Path(sys.executable)
    r = _schtasks("/Create", "/F", "/SC", "ONLOGON", "/TN", f"{TASK_FOLDER}\\dashboard",
                  "/TR", f'"{exe}" "{root / "dashboard.py"}"')
    return r.returncode == 0


# ---------------------------------------------------------------- Linux (a server): systemd user units

UNITS = Path.home() / ".config" / "systemd" / "user"
UNIT_PREFIX = "jobhunter-"


def _systemctl(*args):
    return subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True, timeout=60)


def linux_install(name, run_arg, times=None, every_minutes=None):
    """A systemd user timer that runs `bash run_list.sh <run_arg>` at each "HH:MM" in times (the server's local time,
    set to your time zone by deploy/setup_server.sh), or every `every_minutes`. Returns the timer's name."""
    root = Path(__file__).resolve().parent
    UNITS.mkdir(parents=True, exist_ok=True)
    unit = UNIT_PREFIX + name
    (UNITS / f"{unit}.service").write_text(
        f"[Unit]\nDescription=Job Hunter: {name}\n\n[Service]\nType=oneshot\nWorkingDirectory={root}\n"
        f"EnvironmentFile=-{root / '.env'}\nExecStart=/bin/bash {root / 'run_list.sh'} {run_arg}\n"
        f"StandardOutput=append:{root / 'logs' / ('watch.log' if run_arg == 'watch' else 'list.log')}\n"
        f"StandardError=inherit\nTimeoutStartSec=12h\n")
    if every_minutes:
        when = f"OnBootSec=5min\nOnUnitActiveSec={int(every_minutes)}min\n"
    else:
        when = "".join(f"OnCalendar=*-*-* {t}:00\n" for t in times or [])
    (UNITS / f"{unit}.timer").write_text(f"[Unit]\nDescription=Job Hunter: {name} (schedule)\n\n[Timer]\n{when}"
                                         f"Persistent=true\n\n[Install]\nWantedBy=timers.target\n")
    (root / "logs").mkdir(exist_ok=True)
    _systemctl("daemon-reload")
    _systemctl("enable", "--now", f"{unit}.timer")
    return f"{unit}.timer"


def linux_remove(name):
    unit = UNIT_PREFIX + name
    _systemctl("disable", "--now", f"{unit}.timer")
    for ext in ("timer", "service"):
        (UNITS / f"{unit}.{ext}").unlink(missing_ok=True)
    _systemctl("daemon-reload")


def linux_installed(name):
    return (UNITS / f"{UNIT_PREFIX}{name}.timer").exists()


def linux_dashboard_service():
    """The dashboard as an always-on systemd user service (restarts if it stops; starts at boot with lingering on)."""
    root = Path(__file__).resolve().parent
    UNITS.mkdir(parents=True, exist_ok=True)
    (UNITS / f"{UNIT_PREFIX}dashboard.service").write_text(
        f"[Unit]\nDescription=Job Hunter dashboard\nAfter=network-online.target tailscaled.service\n\n[Service]\n"
        f"WorkingDirectory={root}\nEnvironmentFile=-{root / '.env'}\n"
        f"ExecStart={root / '.venv' / 'bin' / 'python'} {root / 'dashboard.py'} --no-browser\nRestart=always\nRestartSec=5\n"
        f"StandardOutput=append:{root / 'logs' / 'dashboard.log'}\nStandardError=inherit\n\n[Install]\nWantedBy=default.target\n")
    (root / "logs").mkdir(exist_ok=True)
    _systemctl("daemon-reload")
    return _systemctl("enable", "--now", f"{UNIT_PREFIX}dashboard.service").returncode == 0


if __name__ == "__main__":
    if "--dashboard-at-logon" in sys.argv and WINDOWS:
        print("ok" if win_dashboard_at_logon() else "couldn't create the task")
    elif "--dashboard-service" in sys.argv and LINUX:
        print("ok" if linux_dashboard_service() else "couldn't start the dashboard service (see systemctl --user status)")
    else:
        print({"mac": MAC, "windows": WINDOWS, "linux": LINUX, "claude": claude()})
