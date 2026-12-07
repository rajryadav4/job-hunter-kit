#!/usr/bin/env bash
# Job Hunter on a Linux server (Ubuntu 22.04/24.04, x86-64 or ARM such as Oracle Cloud's Always Free Ampere A1).
# Run it on the server as the normal user (ubuntu), not root:
#     bash setup_server.sh
# It installs what Job Hunter needs, gets the code from your private GitHub repo with a read-only deploy key, and
# prepares Claude Code and Tailscale. The steps that need you (adding the deploy key on GitHub, signing in to Tailscale
# and Claude) stop and say what to do; run the script again afterwards and it carries on where it left off.
# Personal files (answers.toml, .env, data/, applications/) are NOT in the repo: deploy/push_data.sh copies them from
# your Mac over Tailscale.
set -euo pipefail

REPO="${JH_REPO:-git@github.com:alex/job-hunter.git}"
DIR="${JH_DIR:-$HOME/job-hunter}"
TZ_NAME="${JH_TZ:-America/Los_Angeles}"   # apply times in config.toml are in this time zone
say() { printf '\n\033[1m== %s\033[0m\n' "$*"; }

if [ "$(id -u)" = "0" ]; then echo "Run this as your normal user (ubuntu), not root."; exit 1; fi

say "Time zone: $TZ_NAME"
sudo timedatectl set-timezone "$TZ_NAME"

say "System packages (Python, LaTeX for the resumes, git, tools)"
sudo apt-get update -y
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y git curl unzip ca-certificates python3 python3-venv python3-pip \
  texlive-latex-base texlive-latex-recommended texlive-latex-extra texlive-fonts-recommended lmodern poppler-utils

say "Tailscale (the private network between your Mac, your phone and this server)"
if ! command -v tailscale >/dev/null; then curl -fsSL https://tailscale.com/install.sh | sh; fi
if ! tailscale ip -4 >/dev/null 2>&1; then
  echo "Sign this server in to YOUR Tailscale account: open the link it prints, on your Mac."
  sudo tailscale up --hostname=job-hunter
fi
echo "Tailscale address: $(tailscale ip -4 | head -1)"

say "Code from GitHub (read-only deploy key)"
if [ ! -d "$DIR/.git" ]; then
  KEY="$HOME/.ssh/jobhunter_deploy"
  if [ ! -f "$KEY" ]; then
    mkdir -p ~/.ssh && chmod 700 ~/.ssh
    ssh-keygen -t ed25519 -N "" -C "job-hunter server (read-only)" -f "$KEY" >/dev/null
  fi
  grep -q "jobhunter_deploy" ~/.ssh/config 2>/dev/null || printf 'Host github.com\n  IdentityFile %s\n  IdentitiesOnly yes\n' "$KEY" >> ~/.ssh/config
  ssh-keyscan -t ed25519 github.com >> ~/.ssh/known_hosts 2>/dev/null
  if ! git clone "$REPO" "$DIR" 2>/dev/null; then
    echo
    echo "Add this read-only deploy key on GitHub, then run this script again:"
    echo "  github.com/alex/job-hunter → Settings → Deploy keys → Add deploy key (leave 'Allow write access' OFF)"
    echo
    cat "$KEY.pub"
    exit 0
  fi
fi
cd "$DIR" && git pull --ff-only

say "Python packages and the browser (Chromium) for applying"
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt
sudo .venv/bin/python -m playwright install-deps chromium
.venv/bin/python -m playwright install chromium

say "Claude Code (tailors the resumes and rates the jobs)"
if [ ! -x "$HOME/.local/bin/claude" ] && ! command -v claude >/dev/null; then curl -fsSL https://claude.ai/install.sh | bash; fi
mkdir -p ~/.claude/skills
ln -sfn "$DIR/skill/jd-resume-tailor" ~/.claude/skills/jd-resume-tailor
if ! grep -q "^CLAUDE_CODE_OAUTH_TOKEN=" "$DIR/.env" 2>/dev/null; then
  echo
  echo "Claude needs a sign-in that works without a browser. After deploy/push_data.sh has copied your .env, run:"
  echo "    ~/.local/bin/claude setup-token"
  echo "open the link it prints on your Mac, sign in, and add the token it shows to $DIR/.env as one line:"
  echo "    CLAUDE_CODE_OAUTH_TOKEN=<the token>"
fi

say "Keep the timers and the dashboard running after you log out"
sudo loginctl enable-linger "$USER"

if [ -f "$DIR/answers.toml" ] && [ -f "$DIR/.env" ]; then
  say "Dashboard service (reachable only through Tailscale, with your secret key)"
  .venv/bin/python platforms.py --dashboard-service
  echo "Dashboard: http://$(tailscale ip -4 | head -1):8787  (open the phone link from the dashboard's Settings on your Mac)"
  echo
  echo "Turn the schedules on when you're ready (the Mac's are off):"
  echo "    cd $DIR && .venv/bin/python shortlist.py --install      # daily search + apply times"
  echo "    cd $DIR && .venv/bin/python watch.py --install          # hourly new-internship check (optional)"
else
  echo
  echo "Next, on your Mac:  bash deploy/push_data.sh ubuntu@job-hunter   (copies answers.toml, .env, data, applications)"
  echo "then run this script again here."
fi
say "Done"
