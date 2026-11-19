# Job Hunter

A personal job-application agent that runs on your own computer. It finds U.S. internships, co-ops and new-grad roles,
scores each one out of 100 against your resume, tailors a resume and cover letter for every job with Claude Code, fills
in and submits the application (or waits for your OK first), and shows everything on a local dashboard.

## Get started (about 30 minutes)

1. You need: a Mac or a Windows PC, [Claude Code](https://claude.com/claude-code) (logged in), Google Chrome, and your
   current resume (PDF or Word).
2. Get this folder onto your computer (`git clone <link>` or unzip it), open it in Claude Code, and send:

   > **Read SETUP_FOR_CLAUDE.md and set Job Hunter up for me.**

3. Claude installs what's missing (Python packages, LaTeX for the PDFs, the browser for applying), then gives you a
   link: **http://127.0.0.1:8787/setup**. Fill in the questionnaire there: text boxes, tick boxes and Yes/No buttons
   for your contact details, education, work authorization, the jobs you want, your rules, your resume and the
   questions every application asks.
4. Tap **Build my resume bank**: Claude turns your resume into the "master resume bank" every tailored resume comes
   from. Check it with Claude: every fact must be true.
5. Do the 2-job practice run Claude walks you through (it fills forms but sends nothing). When you're happy, switch to
   Submit.

## Using it

Open **http://127.0.0.1:8787**. Paste job links or type a request ("search for 5 data science internships in Boston"),
or let your daily apply times run. With **Ask me before sending** on, ready applications wait in a numbered table and
only the ones you tick are sent. **Your details** reopens the questionnaire.

## Your data stays with you

Your answers (`answers.toml`), keys (`.env`), master resume bank, resumes and application history stay in this folder
on your computer and are listed in `.gitignore`, so they never go to Git. Job Hunter never solves CAPTCHAs, never reads
your email, never creates accounts or types passwords, and never invents an answer: anything it can't answer from
your own details is left for you.

## Mac or Windows

Built on macOS, where everything works, including a "Job Hunter" app, Mac notifications and waking the Mac for
night runs. On Windows everything else works too; the schedule uses Task Scheduler and alerts go to your phone (ntfy).
`SETUP_FOR_CLAUDE.md` lists the differences.

## More

- `SETUP_FOR_CLAUDE.md`: the full setup, step by step (for Claude, readable by you).
- `CLAUDE.md`: how the project is built and the rules it never breaks.
- Tests: `.venv/bin/python tests/run_all.py`.
