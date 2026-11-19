#!/usr/bin/env bash
# One-time: keep the dashboard running in the background (starts when you log in) and add a
# "Job Hunter" app to your Applications folder that opens it. Find it with Spotlight or drag it to the Dock.
#   bash setup_app.sh           install
#   bash setup_app.sh remove    uninstall
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
LABEL="com.jobhunter.dashboard"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
APP="$HOME/Applications/Job Hunter.app"
UID_=$(id -u)
PORT="${JH_PORT:-8787}"

if [ "${1:-}" = "remove" ]; then
  launchctl bootout "gui/$UID_/$LABEL" 2>/dev/null || true
  rm -f "$PLIST"; rm -rf "$APP"
  echo "Removed the Job Hunter app and the background dashboard."
  exit 0
fi

[ -x "$DIR/.venv/bin/python" ] || { echo "No .venv found. Follow the README setup first."; exit 1; }
mkdir -p "$HOME/Library/LaunchAgents" "$DIR/logs" "$APP/Contents/MacOS" "$APP/Contents/Resources"

# 1) the dashboard, always running (restarted if it stops)
cat > "$PLIST" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array>
    <string>$DIR/.venv/bin/python</string><string>$DIR/dashboard.py</string><string>--no-browser</string>
  </array>
  <key>EnvironmentVariables</key><dict>
    <key>PATH</key><string>$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/Library/TeX/texbin:/usr/bin:/bin:/usr/sbin:/sbin</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>WorkingDirectory</key><string>$DIR</string>
  <key>StandardOutPath</key><string>$DIR/logs/dashboard.log</string>
  <key>StandardErrorPath</key><string>$DIR/logs/dashboard.log</string>
</dict></plist>
PLIST
# a dashboard started by hand (Job Hunter.command) holds the port: stop it so this one can start
for pid in $(lsof -ti "tcp:$PORT" -sTCP:LISTEN 2>/dev/null); do
  ps -o command= -p "$pid" | grep -q "dashboard.py" && kill "$pid" 2>/dev/null || true
done
launchctl bootout "gui/$UID_/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$UID_" "$PLIST"

# 2) the app: opens the dashboard (and starts it if it isn't running)
cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Job Hunter</string>
  <key>CFBundleDisplayName</key><string>Job Hunter</string>
  <key>CFBundleIdentifier</key><string>com.jobhunter.app</string>
  <key>CFBundleExecutable</key><string>JobHunter</string>
  <key>CFBundleIconFile</key><string>icon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
</dict></plist>
PLIST
cat > "$APP/Contents/MacOS/JobHunter" <<SCRIPT
#!/bin/bash
URL="http://127.0.0.1:$PORT"
if ! curl -s -o /dev/null -m 2 "\$URL"; then
  launchctl kickstart -k "gui/\$(id -u)/$LABEL" 2>/dev/null
  for i in \$(seq 1 30); do curl -s -o /dev/null -m 1 "\$URL" && break; sleep 0.5; done
fi
open "\$URL"
SCRIPT
chmod +x "$APP/Contents/MacOS/JobHunter"
"$DIR/.venv/bin/python" "$DIR/icon.py" --icns "$APP/Contents/Resources/icon.icns"
touch "$APP"

for i in $(seq 1 30); do curl -s -o /dev/null -m 1 "http://127.0.0.1:$PORT" && break; sleep 0.5; done
if curl -s -o /dev/null -m 2 "http://127.0.0.1:$PORT"; then
  echo "The dashboard is running in the background: http://127.0.0.1:$PORT"
else
  echo "The dashboard didn't start. See $DIR/logs/dashboard.log"
fi
echo "Added the Job Hunter app: $APP (open it with Spotlight, or drag it to your Dock)."
