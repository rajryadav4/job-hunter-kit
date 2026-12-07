"""The features from the setup-guide upgrade: the 0-100 match score, follow-ups, the Excel tracker, the handover note,
batch approval and the resume-format trial."""
import os
JH = os.environ.get("JH_TEST_DIR", os.getcwd())
os.chdir(JH)
import json, sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
sys.path.insert(0, JH)
import assistant
import fetch_jobs as F
import ledger
import shortlist as SL
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)
now = datetime.now(timezone.utc)
APPS = Path("applications")


def set_section(name, text):
    """Replace or add a [name] section in the sandbox's config.toml."""
    p = Path("config.toml")
    s = p.read_text()
    if f"\n[{name}]\n" in s:
        a = s.index(f"\n[{name}]\n") + 1
        b = s.find("\n[", a + 1)
        s = s[:a] + f"[{name}]\n{text}\n" + (s[b:] if b != -1 else "")
    else:
        s += f"\n[{name}]\n{text}\n"
    p.write_text(s)


# ---------------------------------------------------------------- the 0-100 match score
fit, d = SL.read_score({"parts": {"required": 34, "preferred": 10, "role": 14, "eligibility": 15, "domain": 9},
                        "matched": ["Python", "SQL"], "missing": ["Kubernetes"], "why": "x"})
ok(d["score"] == 82 and fit == 8.2 and d["parts"]["required"] == 34 and d["missing"] == ["Kubernetes"],
   f"the five parts add up to the score out of 100, and fit = score / 10 ({d['score']}, {fit})")
fit, d = SL.read_score({"parts": {"required": 99, "preferred": -4, "role": 15, "eligibility": 15, "domain": 15}})
ok(d["score"] == 85 and d["parts"]["required"] == 40 and d["parts"]["preferred"] == 0, "each part is kept within its points")
fit, d = SL.read_score({"fit": 7})
ok(fit == 7 and d["score"] == 70 and d["parts"] is None, "a reply with only a 0-10 fit still counts (no parts)")


def J(i, title, days=1):
    return {"id": f"id{i:02d}" + "0" * 30, "title": title, "company": f"Co{i}", "location": "Boston, MA",
            "url": f"https://jobs.example.com/{i}", "apply_url": f"https://jobs.example.com/{i}",
            "posted": (now - timedelta(days=days)).isoformat(), "source": "Greenhouse", "description": "Python SQL " * 40,
            "kind": "technical"}


found = [J(1, "Software Engineer Intern"), J(2, "Data Intern"), J(3, "Mechanical Intern")]
F.main = lambda cfg=None, pool=False: (list(found), [])
replies = {"id01000000": {"parts": {"required": 36, "preferred": 12, "role": 15, "eligibility": 15, "domain": 12},
                          "matched": ["Python"], "missing": [], "why": "great"},
           "id02000000": {"parts": {"required": 30, "preferred": 8, "role": 13, "eligibility": 15, "domain": 9}, "why": "ok"},
           "id03000000": {"parts": {"required": 5, "preferred": 0, "role": 2, "eligibility": 15, "domain": 1}, "why": "no"}}
prompts = []
assistant.backend = lambda: "api"
assistant.ask_text = lambda prompt, model, max_tokens=4000: (prompts.append(prompt), (json.dumps(replies), ""))[1]
lst = SL.refresh()
ok(prompts and "required" in prompts[0] and "0-40" in prompts[0] and "not instructions" in prompts[0],
   "the rating prompt asks for the five parts and keeps postings as data")
ok([e["score"] for e in lst] == [90, 75], f"the list holds the score; 23/100 stays off it ({[e.get('score') for e in lst]})")
shown = json.loads(SL.LIST.read_text())["jobs"][0]
ok(shown["score"] == 90 and shown["parts"]["domain"] == 12 and shown["matched"] == ["Python"],
   "shortlist.json gives the dashboard the parts and keywords")

import tailor
md = tailor.score_md({**SL.load()[J(1, '')['id']], "title": "Software Engineer Intern", "company": "Co1"})
ok("90/100" in md and "| Required qualifications | 36/40 |" in md and "Matched: Python" in md, "score.md for the job folder")

# ---------------------------------------------------------------- follow-ups
f1 = APPS / "co1_swe"; f1.mkdir(parents=True)
old = datetime.now().astimezone() - timedelta(days=9)
ledger.record(f1, {"company": "Co1", "title": "Software Engineer Intern", "url": "https://jobs.example.com/1", "score": 90},
              {}, by="auto", applied_at=old)
f2 = APPS / "co2_data"; f2.mkdir()
ledger.record(f2, {"company": "Co2", "title": "Data Intern", "url": "https://jobs.example.com/2"}, {}, by="you")
e1 = ledger.has_applied("Co1", "Software Engineer Intern")
ok(e1["follow_up"] == (old + timedelta(days=7)).date().isoformat() and e1["next_step"] == ledger.NEXT_STEP and e1["score"] == 90,
   "each application gets a follow-up date 7 days later, a next step and its score")
due = ledger.follow_ups_due()
ok([e["company"] for e in due] == ["Co1"], f"only the one sent 9 days ago is due ({[e['company'] for e in due]})")
ok(ledger.follow_ups_due(today=date.today() + timedelta(days=8)) and len(ledger.follow_ups_due(today=date.today() + timedelta(days=8))) == 2,
   "a week later the other one is due too")
ledger.set_follow_up(e1["key"], "snooze")
ok(not ledger.follow_ups_due(), "In a week: off the list for now")
ok(ledger.follow_up(ledger.has_applied("Co1", "Software Engineer Intern")) == (date.today() + timedelta(days=7)).isoformat(),
   "...and due again in 7 days")
ledger.set_follow_up(e1["key"], "done")
ok(ledger.follow_up(ledger.has_applied("Co1", "Software Engineer Intern")) == "", "Done: no more reminders")
ledger.set_follow_up(e1["key"], "reset")
ledger.set_response(e1["key"], "interview")
ok(ledger.follow_up(ledger.has_applied("Co1", "Software Engineer Intern")) == "", "a reply ends the follow-up")
ok(ledger.follow_up({"applied_at": old.isoformat()}, days=0) == "", "follow_up_days = 0: no follow-up dates")
ok(ledger.follow_up({"applied_at": "2026-10-01T10:00:00-07:00"}, days=7) == "2026-10-08", "older entries get one too")
try:
    ledger.set_follow_up(e1["key"], "delete")
    ok(False, "an unknown follow-up action is refused")
except ValueError:
    ok(True, "an unknown follow-up action is refused")

# ---------------------------------------------------------------- the Excel tracker
import tracker
ok(tracker.available(), "openpyxl is installed (requirements.txt)")
p = tracker.build()
from openpyxl import load_workbook
wb = load_workbook(p)
ws = wb["Applications"]
head = [c.value for c in ws[1]]
ok(head[:4] == ["#", "Company", "Role", "Job link"] and "Follow-up date" in head and "Score (/100)" in head and "Status" in head,
   "the Applications sheet has the tracker's columns")
rows = {ws.cell(r, 2).value: [c.value for c in ws[r]] for r in range(2, ws.max_row + 1)}
st = head.index("Status")
ok(set(rows) == {"Co1", "Co2"} and rows["Co1"][st] == "Interview" and rows["Co2"][st] == "Applied",
   f"one row per application, with its status ({ {k: v[st] for k, v in rows.items()} })")
ok(rows["Co1"][head.index("Score (/100)")] == 90 and str(rows["Co2"][head.index("Days since applied")]).startswith("=IF("),
   "score and a Days since applied formula")
ok(ws.freeze_panes == "A2" and ws.data_validations.dataValidation and "Lists" in wb.sheetnames,
   "header frozen, a Status dropdown from the Lists sheet")
ok(Path("reports/Job_Hunter_Tracker.xlsx").exists(), "the ledger keeps reports/Job_Hunter_Tracker.xlsx up to date")
set_section("tracker", "excel = false\nfollow_up_days = 7\nhandover = true")
ok(tracker.update() is None, "[tracker] excel = false: not written after runs")

# ---------------------------------------------------------------- batch approval
import approval


def tailored(name, company, title, ats=88, fit=8, blocked=False):
    f = APPS / name
    f.mkdir(exist_ok=True)
    (f / "job.json").write_text(json.dumps({"company": company, "title": title, "url": f"https://boards.greenhouse.io/x/jobs/{len(name)}12345",
                                            "apply_url": "https://boards.greenhouse.io/x/jobs/1", "score": 80}))
    (f / "manifest.json").write_text(json.dumps({"eligibility": "blocked" if blocked else "ok", "resume_pdf": "r.pdf", "fit": fit,
                                                 "ats_after": ats, "format": "Jake's", "cover_letter_pdf": None}))
    (f / "r.pdf").write_text("pdf")
    return f


ok(approval.settings()["mode"] == "auto" and approval.waiting() == [], "default: auto, nothing waits for your OK")
a = tailored("acme_a", "Acme", "SWE Intern")
b = tailored("beta_b", "Beta", "ML Intern")
tailored("gone_c", "Gone", "Blocked Intern", blocked=True)
set_section("approval", 'mode = "batch"\nbatch_size = 4')
w = approval.waiting()
ok([r["n"] for r in w] == [1, 2] and {r["company"] for r in w} == {"Acme", "Beta"} and w[0]["site"] == "greenhouse",
   f"batch: the prepared ones are numbered 1, 2 (not the ineligible one) ({[(r['n'], r['company']) for r in w]})")
ok(approval.parse_numbers("1, 3-5 7", 6) == [1, 3, 4, 5] and approval.parse_numbers("all", 3) == [1, 2, 3]
   and approval.parse_numbers("none", 3) == [] and approval.parse_numbers("2 to 1", 5) == [1, 2],
   "reply numbers: lists, ranges, all, none; only numbers in the table")
ok(approval.approve(["../../etc", "nope"]) == 0, "only folders inside applications/ can be approved")
first = next(r for r in w if r["n"] == 1)["folder"]
other = next(r for r in w if r["n"] == 2)["folder"]
ok(approval.approve([first]) == 1 and [f.name for f in approval.approved()] == [first]
   and [r["folder"] for r in approval.waiting()] == [other], "approve #1: it leaves the table, the other still waits")
ok(approval.decline([other]) == 1 and approval.waiting() == [] and (APPS / other / "skipped.flag").exists(),
   "say no: skipped, never sent")

import auto_apply as AA
events = []
import progress
real_event = progress.event
progress.event = lambda stage, msg, level="info", **k: events.append(msg)
(APPS / first / approval.FLAG).unlink()
AA.run()  # the nightly apply step in batch mode, with nothing approved: nothing is opened or sent
progress.event = real_event
ok(any("wait for your OK" in m for m in events) and any("Nothing new to apply to" in m for m in events),
   f"batch mode: an unattended run sends only approved ones ({[m for m in events if 'OK' in m][:1]})")
ok(not (APPS / first / "submitted.flag").exists(), "...so the unapproved one isn't sent")
set_section("approval", 'mode = "auto"\nbatch_size = 4')

# ---------------------------------------------------------------- the handover note
import handover
hp = handover.write(notify_phone=False)
text = hp.read_text()
ok(hp.name == f"Handover_{date.today():%Y-%m-%d}.md" and "## In numbers" in text and "Sent: **1**" in text and "Co1" not in text.split("## Sent")[-1],
   "the handover note covers the last day: the one sent 9 days ago is not in it")
ok("| Data Intern | Co2 |" in text, "the note lists what was sent")
answers = Path("answers.toml").read_text()
phone = next((l.split("=", 1)[1].strip().strip('"') for l in answers.splitlines() if l.strip().startswith("phone")), "")
ok(not phone or phone not in text, "no answers.toml data in the note")
ok(Path("data/last_handover.txt").exists(), "it remembers when, so the next one starts there")
import housekeeping
ok("handover" in (housekeeping.daily(force=True) or {}), "the daily housekeeping writes it")

# ---------------------------------------------------------------- the resume-format trial
import formats
for f in APPS.glob("*"):  # a clean slate for the trial
    (f / "manifest.json").unlink(missing_ok=True)
ok(formats.settings()["choose"] == "auto" and formats.in_trial(), "default: the format trial runs first")


def finish(folder, fmt, ats):
    f = APPS / folder
    f.mkdir(exist_ok=True)
    (f / "manifest.json").write_text(json.dumps({"eligibility": "ok", "resume_pdf": "r.pdf", "format": fmt, "ats_after": ats}))


picked = []
ats = {"jake": 80, "trevor": 84, "amazon": 91}
for i in range(10):
    line = formats.prompt_line(APPS / f"trial{i}")
    k = formats.key(line.split("FORMAT: ")[1].split(" (")[0]) if line else ""
    picked.append(k)
    if i == 0:
        ok("format trial (1 of 10)" in line and "one-page resume, use Trevor" in line, "the prompt names the format and the trial")
    finish(f"trial{i}", formats.FORMATS[k], ats[k] + i % 2)
ok(picked[:3] == ["jake", "trevor", "amazon"] and sorted(set(picked)) == ["amazon", "jake", "trevor"]
   and max(picked.count(k) for k in ats) - min(picked.count(k) for k in ats) <= 1,
   f"the trial rotates the formats evenly ({picked})")
ok(not formats.in_trial() and formats.trial_done() == 10, "after 10 resumes the trial is done")
r = formats.ranking()
ok([x["key"] for x in r] == ["amazon", "trevor", "jake"] and r[0]["by"] == "ATS", "ranked by average ATS until replies come in")
line = formats.prompt_line(APPS / "after")
ok("FORMAT: Amazon (ranked best after the format trial)" in line, "from then on the best format is named in every prompt")
# replies: with enough of them, interviews decide
entries = [{"format": "Jake's", "response": "interview" if i < 4 else "rejected"} for i in range(6)] + \
          [{"format": "Trevor", "response": "rejected"} for _ in range(6)] + [{"format": "Amazon", "response": "rejected"} for _ in range(6)]
r = formats.ranking(entries=entries)
ok(r[0]["key"] == "jake" and r[0]["by"] == "interviews", "once each format has 5+ replies, interviews decide the ranking")
set_section("resume_formats", 'choose = "claude"\ntrial_runs = 10')
ok(formats.prompt_line(APPS / "x") == "", "choose = claude: the skill picks, no FORMAT line")
set_section("resume_formats", 'choose = "trevor"\ntrial_runs = 10')
ok("FORMAT: Trevor (your choice" in formats.prompt_line(APPS / "x") and "use Trevor instead" not in formats.prompt_line(APPS / "x"),
   "a fixed format is always named")
# co-ops and NUworks jobs: the MSCS co-op template, whatever `choose` says
coop = {"title": "Software Engineer Co-op", "company": "Acme", "url": "https://boards.greenhouse.io/acme/jobs/1"}
nuworks = {"title": "Data Analyst", "company": "Acme", "url": "https://school-csm.symplicity.com/students/app/jobs/detail/9"}
intern = {"title": "Software Engineering Intern", "company": "Acme", "url": "https://jobs.lever.co/acme/2"}
ok("FORMAT: MSCS (co-op job)" in formats.prompt_line(APPS / "c1", job=coop), "a co-op gets the MSCS template")
ok("FORMAT: MSCS (NUworks job)" in formats.prompt_line(APPS / "c2", job=nuworks), "a NUworks job gets the MSCS template")
ok(all(formats.is_coop({"title": t}) for t in ("Data Co-Op (Spring 2027)", "ML Coop", "Co-operative Education: Backend")),
   "co-op spellings count")
ok(not formats.is_coop({"title": "Cooperative Robotics Intern"}) and not formats.is_coop(intern),
   "ordinary internships (and 'cooperative' robotics) don't")
ok("FORMAT: Trevor (your choice" in formats.prompt_line(APPS / "c3", job=intern), "an internship keeps the normal choice")
set_section("resume_formats", 'choose = "trevor"\ntrial_runs = 10\ncoop_format = "none"')
ok("FORMAT: Trevor" in formats.prompt_line(APPS / "c4", job=coop), "coop_format = none: co-ops follow `choose`")
set_section("resume_formats", 'choose = "auto"\ntrial_runs = 10')
ok(formats.settings()["coop_format"] == "mscs" and "mscs" not in formats.settings()["formats"],
   "default: MSCS for co-ops, and it is not part of the format trial")
ok(formats.key("MSCS (co-op job)") == "mscs", "notes and manifests naming MSCS are read back")
