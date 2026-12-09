#!/usr/bin/env python3
"""
Run every test against a temporary copy of the project (your real data is never touched).

    python tests/run_all.py

Exit code 0 = everything passed. Claude Code should run this after every change.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = Path(__file__).resolve().parent
SUITES = [  # (file, how to count passes)
    ("test_rules.py", r"(\d+)/(\d+) questions routed"),
    ("test_screen.py", r"(\d+)/(\d+) eligibility cases"),
    ("test_fetch.py", None),
    ("test_selection.py", None),
    ("test_age_ledger.py", None),
    ("test_discovery.py", None),
    ("test_fill.py", None),
    ("test_code.py", None),
    ("test_remote.py", None),
    ("test_import.py", None),
    ("test_browser.py", None),
    ("test_park.py", None),
    ("test_retry.py", None),
    ("test_extension.py", None),
    ("test_proven.py", None),
    ("test_memory.py", None),
    ("test_list.py", None),
    ("test_forms.py", None),
    ("test_sites.py", None),
    ("test_direct.py", None),
    ("test_speed.py", None),
    ("test_review.py", None),
    ("test_responses.py", None),
    ("test_housekeeping.py", None),
    ("test_webapp.py", None),
    ("test_deploy.py", None),
    ("test_upgrade.py", None),
    ("test_setup.py", None),
    ("test_watch.py", None),
    ("test_careerops.py", None),
    ("test_anyway.py", None),
    ("test_ui.py", None),
    ("test_newjobs.py", None),
    ("test_alerts.py", None),
    ("test_formatpick.py", None),
    ("test_networking.py", None),
    ("test_browse.py", None),
    ("test_ashby.py", None),
    ("test_onepage.py", None),
]


def make_sandbox():
    tmp = Path(tempfile.mkdtemp(prefix="jh-test-"))
    for p in ROOT.iterdir():
        if p.suffix in (".py", ".toml", ".html", ".sh") and p.name not in ("answers.toml", "answers.new.toml"):
            shutil.copy(p, tmp / p.name)
    if (ROOT / "deploy").is_dir():
        shutil.copytree(ROOT / "deploy", tmp / "deploy")
    shutil.copy(TESTS / "fixtures" / "answers.toml", tmp / "answers.toml")
    shutil.copy(TESTS / "fixtures" / "config.toml", tmp / "config.toml")  # default settings, not yours
    for d in ("data", "reports", "applications", "logs"):
        (tmp / d).mkdir()
    return tmp


def main():
    failed = 0
    for name, pattern in SUITES:
        tmp = make_sandbox()
        env = {**os.environ, "JH_TEST_DIR": str(tmp), "PYTHONDONTWRITEBYTECODE": "1", "JH_NO_NOTIFY": "1", "JH_FORCE_HEADLESS": "1",
               "JH_PORT": "8799", "JH_NO_CLAUDE": "1", "JH_NO_NETWORK": "1"}  # never texts you; never talks to your real dashboard
        env.pop("ADZUNA_APP_ID", None); env.pop("ADZUNA_APP_KEY", None); env.pop("ANTHROPIC_API_KEY", None)
        env.pop("JH_NTFY_TOPIC", None); env.pop("JH_DASHBOARD_KEY", None)
        r = subprocess.run([sys.executable, str(TESTS / name)], cwd=tmp, env=env, capture_output=True, text=True, timeout=300)
        out = r.stdout + r.stderr
        if pattern:
            m = re.search(pattern, out)
            ok, total = (int(m.group(1)), int(m.group(2))) if m else (0, 1)
        else:
            ok, total = out.count("PASS "), out.count("PASS ") + out.count("FAIL ")
        bad = total - ok or (1 if r.returncode else 0)
        failed += bad
        print(f"{'ok  ' if not bad else 'FAIL'} {name:22} {ok}/{total}")
        if bad:
            for line in out.splitlines():
                if line.startswith("FAIL") or line.startswith("BAD") or "Traceback" in line or "Error" in line:
                    print("     ", line[:160])
        shutil.rmtree(tmp, ignore_errors=True)
    print("\nAll tests passed." if not failed else f"\n{failed} check(s) failed.")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
