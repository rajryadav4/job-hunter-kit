#!/usr/bin/env bash
# One-time setup: run Job Hunter every night and open a report every morning.
#   bash setup_schedule.sh            install (night run 1:00 AM, report 7:30 AM)
#   bash setup_schedule.sh 2 8        install with night run at 2:00 and report at 8:00
#   bash setup_schedule.sh remove     uninstall
#   bash setup_schedule.sh --no-wake 1 7   install without the (password-protected) nightly wake-up
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
AGENTS="$HOME/Library/LaunchAgents"
NIGHT="com.jobhunter.night"; MORNING="com.jobhunter.morning"
UID_=$(id -u)

unload() { launchctl bootout "gui/$UID_/$1" 2>/dev/null || true; rm -f "$AGENTS/$1.plist"; }

if [ "${1:-}" = "remove" ]; then
  unload "$NIGHT"; unload "$MORNING"
  echo "Removed the schedule. (To stop the nightly wake-up too: sudo pmset repeat cancel)"
  exit 0
fi

WAKE=1
ARGS=()
for a in "$@"; do if [ "$a" = "--no-wake" ]; then WAKE=0; else ARGS+=("$a"); fi; done
set -- "${ARGS[@]+"${ARGS[@]}"}"
NIGHT_HOUR="${1:-1}"; MORNING_HOUR="${2:-7}"; MORNING_MIN=30
WAKE_HOUR=$(( (NIGHT_HOUR + 23) % 24 ))
mkdir -p "$AGENTS" "$DIR/logs"
chmod +x "$DIR/run.sh"

cat > "$AGENTS/$NIGHT.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$NIGHT</string>
  <key>ProgramArguments</key><array>
    <string>/usr/bin/caffeinate</string><string>-i</string><string>-s</string>
    <string>/bin/bash</string><string>$DIR/run.sh</string>
  </array>
  <key>StartCalendarInterval</key><dict><key>Hour</key><integer>$NIGHT_HOUR</integer><key>Minute</key><integer>0</integer></dict>
  <key>WorkingDirectory</key><string>$DIR</string>
  <key>StandardOutPath</key><string>$DIR/logs/night.log</string>
  <key>StandardErrorPath</key><string>$DIR/logs/night.log</string>
</dict></plist>
PLIST

cat > "$AGENTS/$MORNING.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$MORNING</string>
  <key>ProgramArguments</key><array>
    <string>/bin/bash</string><string>-c</string>
    <string>cd "$DIR" &amp;&amp; source .venv/bin/activate &amp;&amp; python morning_report.py --open</string>
  </array>
  <key>StartCalendarInterval</key><dict><key>Hour</key><integer>$MORNING_HOUR</integer><key>Minute</key><integer>$MORNING_MIN</integer></dict>
  <key>WorkingDirectory</key><string>$DIR</string>
  <key>StandardOutPath</key><string>$DIR/logs/morning.log</string>
  <key>StandardErrorPath</key><string>$DIR/logs/morning.log</string>
</dict></plist>
PLIST

for L in "$NIGHT" "$MORNING"; do
  plutil -lint "$AGENTS/$L.plist" >/dev/null || { echo "The schedule file $L.plist is invalid"; exit 1; }
  launchctl bootout "gui/$UID_/$L" 2>/dev/null || true
  sleep 1
  if ! launchctl bootstrap "gui/$UID_" "$AGENTS/$L.plist" 2>/tmp/jh_launchctl.err; then
    # older/odd macOS states: fall back to the classic loader
    launchctl unload "$AGENTS/$L.plist" 2>/dev/null || true
    if ! launchctl load -w "$AGENTS/$L.plist" 2>>/tmp/jh_launchctl.err; then
      echo "macOS refused to load $L: $(cat /tmp/jh_launchctl.err)"
      echo "Try: log out and back in, then turn the schedule on again."
      exit 1
    fi
  fi
done

echo "Scheduled: night run at ${NIGHT_HOUR}:00, morning report at ${MORNING_HOUR}:${MORNING_MIN}."
echo
if [ "$WAKE" = 1 ]; then
  echo "Waking the Mac at ${WAKE_HOUR}:55 every night so the run can happen (needs your Mac password once):"
  sudo pmset repeat wakeorpoweron MTWRFSU "$(printf '%02d' "$WAKE_HOUR"):55:00"
  pmset -g sched | sed 's/^/  /'
else
  echo "Nightly wake-up not changed. To let the Mac wake itself, run once in Terminal:"
  echo "  sudo pmset repeat wakeorpoweron MTWRFSU $(printf '%02d' "$WAKE_HOUR"):55:00"
fi
echo
echo "Done. Leave the Mac plugged in, lid open, and logged in (locking the screen is fine)."
echo "Test the night run now with:   launchctl kickstart gui/$UID_/$NIGHT"
echo "Watch it with:                  tail -f \"$DIR/logs/night.log\""
