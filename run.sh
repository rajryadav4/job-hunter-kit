#!/usr/bin/env bash
# Night run (scheduled by setup_schedule.sh): find jobs -> tailor resumes -> apply automatically.
cd "$(dirname "$0")"
mkdir -p logs

# Scheduled jobs start with a bare PATH: add Homebrew, Claude Code, TeX (BasicTeX/MacTeX) and system paths.
export PATH="$HOME/.local/bin:$HOME/.npm-global/bin:/opt/homebrew/bin:/usr/local/bin:/Library/TeX/texbin:/usr/bin:/bin:/usr/sbin:/sbin:$PATH"
[ -x /usr/libexec/path_helper ] && eval "$(/usr/libexec/path_helper)"

source .venv/bin/activate
echo "=== run started $(date '+%Y-%m-%dT%H:%M:%S') ==="
python progress.py start "${JH_TRIGGER:-schedule}"
if [ -f data/tonight.json ]; then
  # "Save for tonight's run" on the dashboard: your links / spreadsheet instead of the usual search, used once
  mkdir -p data/import && mv data/tonight.json "data/import/tonight-$(date '+%Y%m%d-%H%M').json"
  python import_jobs.py --request "$(ls -t data/import/tonight-*.json | head -1)" --nightly
else
  python fetch_jobs.py || { echo "fetch_jobs failed"; python progress.py end error; exit 1; }
  python tailor.py
  python apply.py --auto   # does nothing when auto_apply.mode = "off" in config.toml
fi
python morning_report.py --keep-window
python progress.py end ok
echo "=== run finished $(date '+%Y-%m-%dT%H:%M:%S') ==="
