#!/usr/bin/env bash
# Your top list on a schedule (shortlist.py --install): "refresh" once a day, "slot" at each apply time;
# "watch" every hour for new internships (watch.py --install).
cd "$(dirname "$0")"
mkdir -p logs

# Scheduled jobs start with a bare PATH: add Homebrew, Claude Code, TeX (BasicTeX/MacTeX) and system paths.
export PATH="$HOME/.local/bin:$HOME/.npm-global/bin:/opt/homebrew/bin:/usr/local/bin:/Library/TeX/texbin:/usr/bin:/bin:/usr/sbin:/sbin:$PATH"
[ -x /usr/libexec/path_helper ] && eval "$(/usr/libexec/path_helper)"

source .venv/bin/activate
# keys and the Claude sign-in token (a server has no keychain): KEY=value lines from .env
[ -f .env ] && { set -a; . ./.env; set +a; }
echo "=== $1 started $(date '+%Y-%m-%dT%H:%M:%S') ==="
export JH_TRIGGER="${JH_TRIGGER:-schedule}"
if [ "$1" = "watch" ]; then
  python watch.py --once      # the hourly new-internship check (watch.py --install)
else
  python shortlist.py "--$1"
fi
echo "=== $1 finished $(date '+%Y-%m-%dT%H:%M:%S') ==="
