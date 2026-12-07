# Job Hunter: setup guide for Claude Code

> **For the person:** open this folder in Claude Code and send: **"Read SETUP_FOR_CLAUDE.md and set Job Hunter up for me."**
> Claude installs everything, then opens a questionnaire in your browser. Have your current resume (PDF or Word) ready.
>
> **For Claude:** follow the steps in order. Everything about the person comes from them, through the questionnaire
> (or the chat fallback in step 5). This kit ships with **no personal data**: never guess or invent a fact about
> them, and never copy anything from another person's setup. Read `CLAUDE.md` first: its rules can't be broken.

## What Job Hunter is (tell the person in two sentences)

A local job-application agent: it searches job boards and company career sites for internships / new-grad roles that
fit, scores each one out of 100 against your resume, tailors a resume and cover letter per job with Claude Code (LaTeX
→ PDF), fills and submits the application (or waits for your OK), and shows everything on a dashboard at
http://127.0.0.1:8787. It runs only on your computer; nothing goes to a cloud service except the job sites and Claude.

## Step 1 — Check the computer

Find out the operating system and what's installed. Ask only for what you can't detect.

| Need | macOS | Windows | Check |
|---|---|---|---|
| Python 3.11+ (3.12 recommended) | `brew install python@3.12` or python.org | python.org installer, tick "Add to PATH" | `python3 --version` / `py --version` |
| Claude Code, logged in | already there (you are it) | same | `claude --version` |
| LaTeX (`pdflatex`, `pdftotext`, `pdftoppm`) | `brew install --cask basictex` then `sudo tlmgr install enumitem titlesec needspace marvosym preprint`; `brew install poppler` | MiKTeX (miktex.org, "install missing packages on the fly": Yes) + Poppler for Windows (add its `bin` to PATH) | `pdflatex --version`, `pdftotext -v` |
| Google Chrome (for the extension) | chrome.com | chrome.com | |
| Git | `xcode-select --install` | git-scm.com | `git --version` |

Installers that need the person's password (sudo, Windows admin prompts): show the exact command and let them run it.

**macOS vs Windows.** Built and used daily on macOS. On Windows everything runs (search, tailoring, applying, the
dashboard, the questionnaire, the Excel tracker, the extension); the differences:
- Schedule: Windows Task Scheduler instead of launchd (`python shortlist.py --install` handles both).
- Dashboard in the background: `python platforms.py --dashboard-at-logon` (Task Scheduler, at log on) instead of
  `bash setup_app.sh`. There is no "Job Hunter" app icon; bookmark http://127.0.0.1:8787.
- Notifications: phone alerts through ntfy work everywhere; desktop banners are macOS only.
- `run.sh`, `run_list.sh`, `setup_app.sh`, `setup_schedule.sh` and `Job Hunter.command` are macOS shell scripts: on
  Windows use the Python commands in this guide instead (the top-list schedule replaces the nightly `run.sh`).
- "Stay awake on battery" and the wake-up time on the dashboard are macOS only. A sleeping PC doesn't run its
  apply times: keep it plugged in and set Windows' sleep to Never while plugged in, or apply on demand.
- Paths below use `.venv/bin/python`; on Windows it is `.venv\Scripts\python`.

## Step 2 — Install Job Hunter's Python packages

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m playwright install chromium
```
(Windows: `py -3.12 -m venv .venv`, then `.venv\Scripts\pip ...` and `.venv\Scripts\python -m playwright install chromium`.)

## Step 3 — Install the resume skill

The skill is in `skill/jd-resume-tailor/`. Claude Code finds skills in `~/.claude/skills/`:
- macOS / Linux: `mkdir -p ~/.claude/skills && ln -s "$PWD/skill/jd-resume-tailor" ~/.claude/skills/jd-resume-tailor`
- Windows (no admin needed): `xcopy /E /I skill\jd-resume-tailor %USERPROFILE%\.claude\skills\jd-resume-tailor`
  (a copy: after editing the skill in this folder, copy it again; or use `mklink /J` for a junction).
If a skill with that name already exists, stop and ask the person before replacing it.

Check: `config.toml` → `[profile] tailor_skill = "jd-resume-tailor"`.

## Step 4 — Start the dashboard and open the questionnaire

```bash
.venv/bin/python dashboard.py
```
Run it in the background (it keeps running) and give the person this link: **http://127.0.0.1:8787/setup**
(a new install opens it by itself at http://127.0.0.1:8787). It works only on this computer.

The questionnaire has the five rounds of a good setup interview, as pages with text boxes, tick boxes and Yes/No
buttons:

| Questionnaire step | Covers | Writes |
|---|---|---|
| 1. You | name, email, phone, address, links, 18+, languages | `answers.toml` [personal], [address.home] |
| 2. Education | school, degree, major, dates, GPA, year, earlier degree | `answers.toml` [education]; `config.toml` degree level, graduation |
| 3. Work authorization | citizen / green card / F-1 (CPT/OPT) / needs sponsorship; sponsorship now / later; which jobs to skip | `answers.toml` [work_authorization]; `config.toml` [eligibility] |
| 4. What you're looking for | internship / co-op / new grad / part-time, term, start date, target roles, keywords, places, relocation, work mode, posting age | `config.toml` [search], [selection]; `answers.toml` [availability] |
| 5. Rules and limits | lowest match score, daily limit, ask before sending, apply mode, apply times, phone alerts, follow-ups, Claude model | `config.toml` [list], [auto_apply], [approval], [notify], [tracker], [profile] |
| 6. Your resume | upload, skills not on the resume, always include / never change / never write, one page, format | the skill's `references/original-resumes/`, `data/resume_rules.json`, [resume_formats] |
| 7. Common form questions | employment, pay, on-site, travel, relatives, non-compete, background check, drug test, texts, "how did you hear", EEO (each can be Decline), essay starters | `answers.toml` [experience], [compensation], [misc], [eeo], [essays] |
| 8. Review and finish | one screen with every answer; Save; Build my resume bank | |

While they fill it in, answer questions about it. Wrong work-authorization answers get offers withdrawn later: if
they're unsure (F-1 students especially: CPT, OPT, future H-1B), tell them to check with their school's international
office, and never pick for them.

When they say they're done, check: `.venv/bin/python setup_profile.py --check`. It lists any required answer still
missing. `answers.toml` must not contain "TODO" for anything they meant to answer (TODO = left blank on forms, never a
wrong answer); go through the remaining TODOs with them (`grep -n TODO answers.toml`).

## Step 5 — Chat fallback (only if the browser page can't be used)

Ask the same questions in chat, in the same steps, using AskUserQuestion for choices and yes/no (up to 4 questions
per call) and plain chat for free text. The field list, with every option, is `FIELDS` in `setup_profile.py`. Repeat
each step's answers back in a short list and fix anything wrong. Then save them exactly as the page would:
```bash
.venv/bin/python -c "import json, setup_profile as S; v = S.current(); v.update(json.load(open('my_answers.json'))); print(S.save(v))"
```
(`my_answers.json` = {field id: value}; delete it afterwards. Upload the resume with `S.store_resume(name, bytes)`.)

## Step 6 — Build the master resume bank

On the questionnaire's last page: **Build my resume bank** (or `.venv/bin/python setup_profile.py --bank`). Claude
Code reads the resume(s), `answers.toml` and the resume rules and writes
`skill/jd-resume-tailor/references/master-resume-bank.md` from `master-resume-bank.TEMPLATE.md`, then fills the
header and education in the resume and cover-letter templates (`assets/*.tex`).

Then review it **with the person**, section by section:
- every "(confirm)" mark: ask, fix, remove the mark;
- every number, date, title and employer must match their real resume exactly;
- Section 0 (applicant rules): always include, never change, never write, header city, pages, work authorization;
- Section 11 (role playbook): which projects lead for each kind of job they target.
- Optional, from Amazon's resume guide (`references/amazon-resume-guide-2026.md`): bullets without numbers. Ask for a
  real number only if they have one; never make one up.
Then compile one template to check LaTeX works:
`.venv/bin/python skill/jd-resume-tailor/scripts/build_resume.py skill/jd-resume-tailor/assets/jake_resume_template.tex --max-pages 2`
(placeholders print as text; that's fine for this check). Install any missing LaTeX package it names.

Update `config.toml` → `[selection] core_skills` and `other_skills` from the bank's skills inventory (lowercase:
core skills count double when ranking jobs), and `[sources]` company boards if they named companies to put first
(`greenhouse = ["stripe", ...]`: the board name from boards.greenhouse.io/<name>).

**Daily outreach (Networking tab):** once the bank exists, fill `[outreach]` in `answers.toml` from it (the template is
at the end of `answers.example.toml`): current role and school, the school's nickname for alumni notes (ask them),
target titles, 5-8 background bullets, skills, what makes them stand out, and 3-5 `credibility` lines: one real thing
from their work each, written to follow "I ...", with no numbers, plus keywords that match the job titles it suits.

## Step 7 — Optional extras (ask; each is a yes/no)

- **Phone alerts (ntfy):** install the free ntfy app, then the dashboard's Phone panel shows a private topic to
  subscribe to (stored in `.env`). Alerts carry job titles, companies and counts only.
- **Dashboard on the phone (Tailscale):** install Tailscale on the computer and the phone (same account), set
  `[remote] tailscale = true`; the Phone panel gives a secret link.
- **Chrome extension** (fills a form in their own Chrome; they press Submit): `chrome://extensions` → Developer mode
  → Load unpacked → the `extension/` folder; paste the key from the dashboard (Phone and notifications → Chrome
  extension).
- **Claude API key** (faster ratings and the helper for stuck forms): the dashboard's Claude helper panel; without
  one, Job Hunter uses their Claude Code login.
- **Adzuna** (one more job source, free key at developer.adzuna.com): `ADZUNA_APP_ID` / `ADZUNA_APP_KEY` in `.env`.
- **career-ops** (searches thousands of company job boards; the dashboard's Find jobs and New jobs tabs): needs Node.js
  22+ (`brew install node` / nodejs.org). In their home folder run `npx @santifer/career-ops init` (it clones into
  `~/career-ops` and installs), then open `~/career-ops` in Claude Code and let it run its first-time setup from their
  resume. In Job Hunter's `config.toml` set `[sources.careerops] enabled = true` (and `root` if it isn't `~/career-ops`).
  The hourly new-job check (Step 8) then searches career-ops' company list every hour.

## Step 8 — Dashboard in the background and the schedule (ask first)

- macOS: `bash setup_app.sh` (dashboard always running + a "Job Hunter" app in ~/Applications).
- Windows: `.venv\Scripts\python platforms.py --dashboard-at-logon`.
- Apply times (their answer in Rules and limits): `.venv/bin/python shortlist.py --install` (daily search at
  `[list] refresh_at`, applying at `[list] times`; macOS launchd or Windows Task Scheduler). Show them the times and
  confirm before installing; `--remove` turns it off.

## Step 9 — Dry run: 2 jobs

1. Make sure `[auto_apply] mode = "dry-run"` (the questionnaire's default "Practice").
2. On the dashboard, **What should it apply to?** → paste 2 real job links they like (or "search for 2 software
   engineering internships") → tick **Practice** → **Tailor and apply**. Practice fills the forms and saves
   screenshots, but sends nothing.
3. Ask them to open both tailored resumes and cover letters (Applications panel) and check every line. Fix the bank
   or the rules from what they say.
4. Ask them to look at one filled form (**See what happened**). Fix `answers.toml` from anything wrong, and add a
   `[[rule]]` for any question it didn't match.
5. Only when they're happy: switch **When a resume is ready** to **Submit** on the dashboard (with **Ask me before
   sending** on, nothing goes out until they tick it in the Waiting for your OK table).

## Step 10 — Tests and hand-over

Run `.venv/bin/python tests/run_all.py` (about 20 minutes; it uses a temporary copy and mocked networks, never their
data) and report the result. Then tell them, in a few lines:
- the dashboard link and the setup link (**Your details** on the dashboard reopens the questionnaire);
- where things land: `applications/<job>/` (resume, cover letter, score.md, answers sent, screenshots),
  `reports/Job_Hunter_Tracker.xlsx`, `reports/handover/` (a daily note), `answers.toml`, the master bank;
- that `answers.toml`, `.env`, `data/`, `applications/`, `reports/`, `logs/` and their master bank never go to Git
  (check `.gitignore` includes `skill/*/references/master-resume-bank.md` and `skill/*/references/original-resumes/`).

## What this kit deliberately doesn't do (tell them if they ask)

- **No LinkedIn scraping behind a login, and no signing in to Workday / Taleo / iCIMS / Oracle / SuccessFactors.**
  Job Hunter never creates accounts or types passwords; account-wall sites are skipped (or opened for you in Chrome
  with the extension, where you sign in yourself).
- **No CAPTCHA solving and no reading your email** for verification codes: those jobs wait in "Needs you", and you
  type an emailed code on the dashboard yourself.
- **Applicant counts** ("under 100 applicants") aren't used: the job sources it reads don't publish them.
- **One application per company** isn't enforced (it never applies twice to the same job).
