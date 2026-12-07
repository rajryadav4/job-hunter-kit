#!/usr/bin/env bash
# Copy Job Hunter's personal files from this Mac to the server, over Tailscale (encrypted, never through GitHub):
#     bash deploy/push_data.sh ubuntu@job-hunter
# answers.toml, .env, data/ (the never-twice ledger, the pool, learned answers), applications/ (resumes, cover
# letters, records) and reports/. The browser profile (logins) and machine-specific files stay behind.
# Run it once when moving. After that the server is the one that applies: keep the Mac's schedules off.
set -euo pipefail
cd "$(dirname "$0")/.."
DEST="${1:?usage: bash deploy/push_data.sh ubuntu@job-hunter}"
DIR="${2:-job-hunter}"

if launchctl list 2>/dev/null | grep -q "com.jobhunter.list-apply\|com.jobhunter.watch"; then
  echo "This Mac's apply schedules are still on. Turn them off first (only one machine may apply):"
  echo "    .venv/bin/python shortlist.py --remove && .venv/bin/python watch.py --remove"
  exit 1
fi
if pgrep -f "shortlist.py|apply.py|import_jobs.py|tailor.py" >/dev/null; then
  echo "A Job Hunter run is going on this Mac. Wait for it to finish (or stop it), then run this again."
  exit 1
fi

echo "Copying to $DEST:~/$DIR ..."
ssh "$DEST" "test -d $DIR/.git" || { echo "Run deploy/setup_server.sh on the server first (it gets the code)."; exit 1; }
rsync -az answers.toml .env "$DEST:$DIR/"
ssh "$DEST" "chmod 600 $DIR/answers.toml $DIR/.env"
rsync -az --exclude 'browser-profile/' --exclude 'live/' --exclude 'run.json' --exclude '*.tmp' \
  --exclude 'remote_url.txt' --exclude 'prepare_stop' data/ "$DEST:$DIR/data/"
rsync -az --exclude 'build/' applications/ "$DEST:$DIR/applications/"
rsync -az reports/ "$DEST:$DIR/reports/"
echo
echo "Done. On the server run:  bash ~/$DIR/deploy/setup_server.sh"
echo "From now on open the server's dashboard (Tailscale) instead of this Mac's."
