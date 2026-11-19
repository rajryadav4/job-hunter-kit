#!/usr/bin/env bash
# Your top list on a schedule (shortlist.py --install): "refresh" once a day, "slot" at each apply time.
cd "$(dirname "$0")"
mkdir -p logs

# Scheduled jobs start with a bare PATH: add Homebrew, Claude Code, TeX (BasicTeX/MacTeX) and system paths.
export PATH="$HOME/.local/bin:$HOME/.npm-global/bin:/opt/homebrew/bin:/usr/local/bin:/Library/TeX/texbin:/usr/bin:/bin:/usr/sbin:/sbin:$PATH"
[ -x /usr/libexec/path_helper ] && eval "$(/usr/libexec/path_helper)"

source .venv/bin/activate
echo "=== $1 started $(date '+%Y-%m-%dT%H:%M:%S') ==="
export JH_TRIGGER="${JH_TRIGGER:-schedule}"
python shortlist.py "--$1"
echo "=== $1 finished $(date '+%Y-%m-%dT%H:%M:%S') ==="
