# Job Hunter on a free cloud server

Job Hunter runs the same on a Linux server as on the Mac: daily search, Claude rating, tailoring, the apply times, the
apply queue and the dashboard. The server is private: it is reachable only through your Tailscale network, and the
dashboard still needs your secret key. Only one machine applies; once the server runs, the Mac's schedules stay off.

**Server:** Oracle Cloud *Always Free*, an Ampere A1 VM (ARM): 2–4 OCPUs, 12–24 GB memory, Ubuntu 24.04. Free with
no time limit (Oracle asks for a card at sign-up to verify you; Always Free resources aren't charged).

## 1. Create the server (you)
1. Sign up at cloud.oracle.com (Home region: **US West (San Jose)** or **US West (Phoenix)**).
2. Compute → Instances → **Create instance**:
   - Image: **Canonical Ubuntu 24.04**; Shape: **Ampere → VM.Standard.A1.Flex**, 4 OCPUs, 24 GB (or 2 / 12).
   - Networking: the default VCN with a **public IPv4** (needed once, for the first SSH).
   - SSH keys: **Paste public key** → the contents of `~/.ssh/id_ed25519.pub` on your Mac.
   - Boot volume: 100 GB (inside the free 200 GB).
   - "Out of host capacity"? Try another availability domain, or 2 OCPUs / 12 GB, or again later.
3. Note the **public IP** it shows.

## 2. Set it up (Claude can do this over SSH with you)
From the Mac (the repo is private, so the script travels by scp the first time):
```bash
scp deploy/setup_server.sh ubuntu@<public-ip>:
ssh ubuntu@<public-ip> bash setup_server.sh
```

The script stops twice for you:
- **Tailscale:** open the link it prints and sign the server in to your Tailscale account (the same one as your Mac and
  phone). Sign the Mac's Tailscale app in too.
- **GitHub deploy key:** add the read-only key it prints at github.com/alex/job-hunter → Settings → Deploy keys.

Run it again after each; it carries on.

## 3. Move your data (from the Mac)
```bash
.venv/bin/python shortlist.py --remove; .venv/bin/python watch.py --remove   # the Mac stops applying
bash deploy/push_data.sh ubuntu@job-hunter
```

## 4. Sign Claude in and start
On the server: `~/.local/bin/claude setup-token`, open the link on your Mac, then add the token to `~/job-hunter/.env`
as `CLAUDE_CODE_OAUTH_TOKEN=...`. Run `bash setup_server.sh` once more: it starts the dashboard service. Then turn on
the schedules from the server's dashboard (Auto Apply → Turn on) or:
```bash
cd ~/job-hunter && .venv/bin/python shortlist.py --install && .venv/bin/python watch.py --install
```

## Day to day
- Open the server's dashboard: `http://job-hunter:8787` from any device on your Tailscale (the first time, the secret
  phone link from Settings).
- Updates: `git push` on the Mac, then on the server `cd ~/job-hunter && git pull && systemctl --user restart jobhunter-dashboard`.
- Logs: `~/job-hunter/logs/` (list.log, watch.log, dashboard.log); timers: `systemctl --user list-timers`.
- Once Tailscale works, you can close port 22 to the internet in the Oracle security list and SSH as `ubuntu@job-hunter`.

## What stays on the Mac
- The Chrome extension and "Open in Chrome" for applications that need you (human checks, account sites).
- Until the extension learns the server's address, finish those by hand and record them with **Tracker → Add
  application**, so the server's never-twice record knows.
