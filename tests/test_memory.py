import os
JH = os.environ.get("JH_TEST_DIR", os.getcwd())
os.chdir(JH)
import json, sys, tomllib
from pathlib import Path
sys.path.insert(0, JH)
import apply as A
import assistant
import auto_apply
import memory
from playwright.sync_api import sync_playwright
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)
ans = tomllib.load(open("answers.toml", "rb"))
NOFILES = {"resume": None, "cover": None}
new_log = lambda: {"filled": [], "todo": [], "unmatched": [], "skipped": [], "resume_done": True}

# ---- dates written the way each box wants them
ok(A.date_for("May 27, 2027", {"type": "date"}) == "2027-05-27", "date box: May 27, 2027 -> 2027-05-27")
ok(A.date_for("May 27, 2027", {"type": "text", "placeholder": "MM/DD/YYYY"}) == "05/27/2027", "MM/DD/YYYY box gets 05/27/2027")
ok(A.date_for("September 2025", {"type": "month"}) == "2025-09", "month box: September 2025 -> 2025-09")
ok(A.date_for("May 2028", {"type": "date"}) == "2028-05-01", "a month-only answer in a date box is the 1st")
ok(A.date_for("Sept 2025", {"type": "text", "placeholder": "mm/yyyy"}) == "09/2025", "Sept 2025 in an mm/yyyy box")
ok(A.date_for("Summer 2027", {"type": "date"}) == "Summer 2027", "no date in the answer: left as it is")
ok(A.date_for("May 27, 2027", {"type": "text", "placeholder": "Your answer"}) == "May 27, 2027", "plain text box unchanged")

# ---- employment block with whole-date boxes; a "Start date" further down is your availability
EMP = """<form>
<label for=co>Company</label><input id=co>
<label for=ti>Title</label><input id=ti>
<label for=sd>Start date</label><input id=sd type=month>
<label for=ed>End date</label><input id=ed placeholder="MM/DD/YYYY">
<label for=sc>School</label><input id=sc>
<label for=ge>End date</label><input id=ge type=date>
""" + "".join(f"<label for=x{i}>LinkedIn {i}</label><input id=x{i}>" for i in range(11)) + """
<label for=av>Start date</label><input id=av type=date>
</form>"""
with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_page(); page.set_content(EMP)
    log = new_log()
    A.fill_frame(page.main_frame, ans, {}, NOFILES, log)
    v = {i: page.input_value(f"#{i}") for i in ("co", "ti", "sd", "ed", "ge", "av")}
    ok((v["co"], v["ti"]) == ("Acme", "Software Engineer"), "employment: company name and title filled")
    ok(v["sd"] == "2025-09", f"employment start date is the job's, as a month box wants it ({v['sd']!r})")
    ok(v["ed"] == "08/01/2026", f"employment end date in an MM/DD/YYYY box ({v['ed']!r})")
    ok(v["ge"] == "2028-05-01", f"education end date is graduation ({v['ge']!r})")
    ok(v["av"] == "2027-05-27", f"a Start date far below the blocks is your availability ({v['av']!r})")
    b.close()

# ---- the memory: learning from what you typed
memory.LEARNED.unlink(missing_ok=True)
job = {"company": "Amplify", "title": "SWE Intern"}
seen = {"First Name": {"a": "Alex", "type": "text"},
        "Tell us one thing that's not on your resume that you're proud of.": {"a": "I led 30+ volunteers for a 3,000-attendee expo.", "type": "textarea"},
        "Do you have any upcoming offer deadlines?": {"a": "No", "type": "radio", "options": ["Yes", "No"]},
        "Why Amplify?": {"a": "Because Amplify builds tools for teachers.", "type": "textarea"},
        "Password": {"a": "hunter2", "type": "text"},
        "Portfolio notes": {"a": "Typed by the helper", "type": "text"}}
log = {"filled": [("First Name", "Alex")], "helper": ["Typed by the helper"]}
n = memory.learn(seen, log, job)
L = {e["q"]: e for e in memory.load()}
ok(n == 3 and "First Name" not in L, f"learns only what you typed yourself ({n} learned)")
ok("Password" not in L, "never learns passwords")
ok("Portfolio notes" not in L, "never learns what the Claude helper typed")
ok(L["Why Amplify?"]["specific"], "an answer naming the company is marked as for that company only")

hit = memory.lookup("Tell us one thing not on your resume that you are proud of")
ok(hit and hit["a"].startswith("I led"), "same question, slightly different wording: your answer")
ok(memory.lookup("Why Amplify?") is None, "a company-specific answer is never reused")
ok(memory.lookup("Do you NOT have any upcoming offer deadlines?") is None, "a question with an extra 'not' never matches")
ok(memory.lookup("What is your favorite color?") is None, "an unrelated question doesn't match")
ok(memory.lookup("Do you have any upcoming offer deadlines?", ["Yes", "No"])["a"] == "No", "a choice question matches its options")
ok(memory.lookup("Do you have any upcoming offer deadlines?", ["Within 2 weeks", "Later"]) is None,
   "a learned answer that isn't one of the form's options isn't used")
ok(any(e["question"] == "Why Amplify?" for e in memory.examples("Why Stripe?")),
   "a company-specific answer is still an example for Claude")

# ---- learned answers fill the next form
NEXT = """<form>
<label for=pr>Tell us one thing that is not on your resume that you are proud of</label><textarea id=pr></textarea>
<fieldset><legend>Do you have any upcoming offer deadlines?</legend>
  <label><input type=radio name=dl value=y>Yes</label><label><input type=radio name=dl value=n>No</label></fieldset>
<label for=wa>Why Amplify?</label><textarea id=wa></textarea>
</form>"""
with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_page(); page.set_content(NEXT)
    log = new_log()
    A.fill_frame(page.main_frame, ans, {}, NOFILES, log)
    ok(page.input_value("#pr").startswith("I led"), "textarea filled with your learned answer")
    ok(page.is_checked("input[value=n]"), "radio question answered the way you did before")
    ok(page.input_value("#wa") == "", "company-specific answer not copied into another form")
    ok(set(log.get("learned", [])) >= {"Do you have any upcoming offer deadlines?"}, "learned answers are marked in the log")

    # what was in the form when it was sent, and where each answer came from
    page.fill("#wa", "I like what you build.")
    sent = memory.keep({}, page)
    rows = {r["q"]: r for r in memory.write_sent(Path("."), job, sent, log, "you")}
    ok(rows["Do you have any upcoming offer deadlines?"]["source"] == "learned from you", "record: learned answers say so")
    ok(rows["Why Amplify?"]["source"] == "you (in the browser)" and rows["Why Amplify?"]["a"] == "I like what you build.",
       "record: what you typed yourself is in it")
    ok(json.loads(Path("answers_submitted.json").read_text())["answers"], "answers_submitted.json written")
    A.write_answers(Path("."), job, log, "sent by you", list(rows.values()))
    md = Path("answers_used.md").read_text()
    ok("What was in the form when it was sent" in md and "I like what you build." in md, "answers_used.md shows the answers as sent")

    # optional questions still empty go to Claude; demographic ones and lone consent boxes never do
    page.set_content("""<form>
<label for=a>Work experience</label><textarea id=a></textarea>
<label for=g>Gender</label><select id=g><option value="">Select</option><option>Male</option></select>
<label for=r>Required thing</label><input id=r required>
<label><input type=checkbox id=c> Send me news</label>
<label for=d>Done</label><input id=d value="x">
</form>""")
    page.evaluate(A.SCAN_JS)
    opt = [f["label"] for _, f in auto_apply.scan_optional(page, new_log())]
    ok(opt == ["Work experience"], f"only the empty optional question is sent to Claude ({opt})")
    b.close()

# ---- Claude: the API is used when there's a key; your past answers go along as examples
asked = {}
assistant.backend = lambda: "api"
assistant.ask_text = lambda prompt, model, max_tokens=4000: (asked.setdefault("p", prompt),
                                                               ('{"Tell us about a project you are proud of": "My Demo Project."}', ""))[1]
Path("app").mkdir(exist_ok=True)
got = auto_apply.ask_claude(Path("app"), job, [{"q": "Tell us about a project you are proud of", "type": "textarea",
                                                 "required": False}], Path("skill"), "")
ok(got == {"Tell us about a project you are proud of": "My Demo Project."}, "Claude API answer parsed")
ok("your_past_answers" in asked.get("p", "") and "I led 30+ volunteers" in asked["p"], "your past answers are sent as examples")
ok("SKIP" in asked["p"] and "F-1" in asked["p"], "prompt: optional questions may be skipped; visa status is never changed")

# ---- tests never reach a real Claude
import importlib
importlib.reload(assistant)
ok(assistant.backend() is None, "JH_NO_CLAUDE keeps tests away from real Claude")

# ---- Forget
key = memory.load()[0]["key"]
ok(memory.forget(key) and all(e["key"] != key for e in memory.load()), "Forget removes a learned answer")

# ---- sent by you in the browser: the record is saved and what you typed is learned
f = Path("applications") / "acme_intern"
f.mkdir(parents=True, exist_ok=True)
(f / "manifest.json").write_text("{}")
j = {"company": "Acme", "title": "Data Intern", "url": "https://jobs.example.com/acme/1"}
auto_apply.SEEN[f.name] = {"First Name": {"a": "Alex", "type": "text"},
                           "Which office would you prefer?": {"a": "Boston", "type": "text"}}
auto_apply.mark_sent(f, j, "you", True, "finished by you in the browser", {"filled": [("First Name", "Alex")]})
rows = json.loads((f / "answers_submitted.json").read_text())["answers"]
ok({r["q"]: r["source"] for r in rows} == {"First Name": "your answers file", "Which office would you prefer?": "you (in the browser)"},
   "mark_sent saves what was sent and where each answer came from")
ok(memory.lookup("Which office would you prefer?")["a"] == "Boston", "mark_sent by you: your answer is learned")
ok(f.name not in auto_apply.SEEN, "the form reading is cleared once sent")

# ---- teaching from a pasted application (a Workday Review page)
memory.LEARNED.unlink(missing_ok=True)
PASTED = """Application Questions
Are you 16 years of age or older?*

Yes
Are you currently employed by a contractor/vendor working at Badger Meter? (If Yes, Please List)*

No
Are you legally authorized to work in the United States?*

Yes, I am legally authorized to work in the United States.
What is your highest level of education completed?*

Master's degree
This position will require you to be onsite 5 days a week. Does this align to your expectations?*

Yes
What is your desired wage/salary range?

No Response"""
n, conflicts, kept = memory.teach(PASTED, "Badger Meter", "SWE Intern", ans)
L = {e["q"]: e for e in memory.load()}
ok(L.get("Are you 16 years of age or older?", {}).get("a") == "Yes", "a pasted answer with no rule is learned")
ok(L["Are you currently employed by a contractor/vendor working at Badger Meter? (If Yes, Please List)"]["specific"],
   "a question naming the company is learned as an example only")
ok(not any("authorized" in q for q in L) and any("authorized" in q for q, _ in kept), "answers your file already has aren't learned")
ok([c["q"] for c in conflicts] == ["What is your highest level of education completed?"] and conflicts[0]["key"] == "education.highest_degree",
   f"an answer different from your answers file is shown to you, not learned ({[c['q'] for c in conflicts]})")
ok(not any("wage" in q for q in L), "'No Response' isn't an answer")

# ---- a question with instructions under it (an earlier's Workday), and questions without them in between
P2 = """How Did You Hear About Us?
Company Website
Have you been previously employed by Acme?
No
Are you 18 years of age or older?*

Yes
What degree are you currently pursuing?

You must be currently pursuing a degree to be eligible.*

Masters
What is your expected degree completion date?

Your expected graduation date should reflect the date you expect to complete all planned education.

If you do not know the exact date, choose the first day of your anticipated graduation month.*

05/22/2028
Are you currently, or have you previously worked in a contingent/contractor capacity for Acme?*

No"""
got = dict(memory.from_text(P2))
ok(got.get("Have you been previously employed by Acme?") == "No", "a short answer isn't taken from the next question")
ok(got.get("What degree are you currently pursuing?") == "Masters", "instructions under a question are skipped")
ok(got.get("What is your expected degree completion date?") == "05/22/2028", "several lines of instructions are skipped")
import apply as A2
ok(A2.answer_for("Have you worked in a contingent/contractor capacity for Acme?", ans, {})[0] is None,
   "'capacity' doesn't match the City rule")
ok(A2.date_parts("05/22/2028") == (2028, 5, 22) and A2.date_for("09/2025", {"type": "month"}) == "2025-09", "MM/DD/YYYY dates are read")
memory.LEARNED.unlink(missing_ok=True)
n, conflicts, kept = memory.teach(P2, "Acme", "Intern", ans)
ok(any(q.startswith("What is your expected degree completion") for q, _ in kept),
   "05/22/2028 agrees with 'May 2028' in your answers file")

# ---- settling a difference: "use this from now on" changes that one answer in answers.toml
from pathlib import Path as P3
af = P3("answers_copy.toml")
af.write_text(P3("answers.toml").read_text())
memory.set_answer("misc.how_did_you_hear", "Job Fair", af)
t = tomllib.loads(af.read_text())
ok(t["misc"]["how_did_you_hear"] == "Job Fair" and t["personal"] == ans["personal"] | {k: t["personal"][k] for k in t["personal"]},
   "an answer is changed in your answers file, the rest left as it was")
ok("# a form with no job-board choice" in af.read_text(), "comments are kept")
bad = 0
for k in ("misc.not_there", "rule.match", "../x", "misc"):
    try:
        memory.set_answer(k, "x", af)
    except ValueError:
        bad += 1
ok(bad == 4, "only answers already in the file can be changed")
memory.set_answer("misc.how_did_you_hear", 'He said "hi" \\ there', af)
ok(tomllib.loads(af.read_text())["misc"]["how_did_you_hear"] == 'He said "hi" \\ there', "quotes and backslashes are written safely")

# a number the form reformatted ("5555550142" -> "(555) 555-0142") is the same answer, not one you changed
ok(memory._same("5555550142", "(555) 555-0142") and memory._same("5555550142", "+1 555-555-0142"), "reformatted phone = same answer")
ok(not memory._same("2027", "2028") and not memory._same("5555550142", "2064933488"), "a different number is still different")
before = len(memory.load())
n = memory.learn({"Phone*": {"a": "(555) 555-0142", "type": "tel", "options": []}}, {"filled": [("Phone*", "5555550142")]},
                 {"company": "Wing", "title": "Intern"})
ok(n == 0 and len(memory.load()) == before, "...so it isn't learned as your correction")

# (Ashby) an unlabelled box ticked beside the "Yes" button isn't part of the answer
class SnapPage:
    def __init__(self, fields): self.frames = [SnapFrame(fields)]
class SnapFrame:
    def __init__(self, fields): self.fields = fields
    def evaluate(self, js): return self.fields
snap = memory.snapshot(SnapPage([
    {"label": "Are you legally authorized to work in the US?", "type": "radio", "option": "", "checked": True},
    {"label": "Are you legally authorized to work in the US?", "type": "button", "option": "Yes", "checked": True},
    {"label": "Are you legally authorized to work in the US?", "type": "button", "option": "No", "checked": False},
    {"label": "I agree to the terms", "type": "checkbox", "option": "", "checked": True}]))
ok(snap["Are you legally authorized to work in the US?"]["a"] == "Yes", f"'Yes', not 'checked; Yes' ({snap['Are you legally authorized to work in the US?']['a']!r})")
ok(snap["I agree to the terms"]["a"] == "checked", "a lone box with no label of its own is still 'checked'")
ok(memory._same("May 27, 2027", "05/27/2027") and memory._same("May 27, 2027", "2027-05-27") and not memory._same("May 27, 2027", "06/27/2027"),
   "a date the form wrote its own way is the same answer")
