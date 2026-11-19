#!/bin/bash
# Double-click this file to open the Job Hunter dashboard in your browser.
# (After bash setup_app.sh, use the Job Hunter app instead: the dashboard then runs in the background.)
cd "$(dirname "$0")"
if curl -s -o /dev/null -m 2 http://127.0.0.1:8787; then
  open http://127.0.0.1:8787
  exit 0
fi
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/Library/TeX/texbin:$PATH"
[ -x /usr/libexec/path_helper ] && eval "$(/usr/libexec/path_helper)"
source .venv/bin/activate
echo "Job Hunter dashboard is running. Keep this window open while you use it; close it to stop."
python dashboard.py
