"""The few things that differ between macOS, Windows and Linux: finding the Claude Code command, opening a file or a
link in Chrome, and the daily schedule. Job Hunter was built on a Mac (launchd, Notification Center); on Windows the
schedule uses Task Scheduler (schtasks) and alerts go to the phone (ntfy) only."""
import shutil
import subprocess
import sys
from pathlib import Path

MAC, WINDOWS = sys.platform == "darwin", sys.platform == "win32"


def claude():
    """The Claude Code command: its full path when it's found (on Windows that's claude.cmd, which subprocess can't
    find by the bare name), else "claude"."""
    return shutil.which("claude") or "claude"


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


if __name__ == "__main__":
    if "--dashboard-at-logon" in sys.argv and WINDOWS:
        print("ok" if win_dashboard_at_logon() else "couldn't create the task")
    else:
        print({"mac": MAC, "windows": WINDOWS, "claude": claude()})
