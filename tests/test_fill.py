import os
JH = os.environ.get("JH_TEST_DIR", os.getcwd())
os.chdir(JH)
import sys, tomllib
sys.path.insert(0, JH)
import apply as A
from playwright.sync_api import sync_playwright
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)
ans = tomllib.load(open("answers.toml", "rb"))
open("resume.pdf", "wb").write(b"%PDF-1.4\n%test\n")
files = {"resume": os.path.abspath("resume.pdf"), "cover": None}

# Like newer Greenhouse forms: uploading the resume "parses" it and blanks the name fields.
FORM = """<form>
<label for=fn>First Name *</label><input id=fn name=first_name required>
<label for=ln>Last Name *</label><input id=ln name=last_name required>
<label for=em>Email *</label><input id=em name=email required>
<label for=cv>Resume/CV</label><input id=cv type=file>
</form>
<script>
document.getElementById('cv').addEventListener('change', () => setTimeout(() => {
  document.getElementById('fn').value = ''; document.getElementById('ln').value = '';
}, 300));
</script>"""

# A form that clears the first name every time it changes: give up and leave it for you.
STUBBORN = """<form>
<label for=fn>First Name *</label><input id=fn name=first_name required>
</form>
<script>
document.getElementById('fn').addEventListener('input', e => setTimeout(() => { e.target.value = ''; }, 100));
</script>"""

with sync_playwright() as p:
    b = p.chromium.launch()
    page = b.new_page()
    page.set_content(FORM)
    log = {"filled": [], "todo": [], "unmatched": [], "skipped": [], "resume_done": False}
    A.fill_frame(page.main_frame, ans, {}, files, log)
    page.wait_for_timeout(1000)
    fn, ln = page.input_value("#fn"), page.input_value("#ln")
    ok(fn == ans["personal"]["first_name"], f"first name kept after resume upload ({fn!r})")
    ok(ln == ans["personal"]["last_name"], f"last name kept after resume upload ({ln!r})")
    ok(page.input_value("#em") == ans["personal"]["email"], "email filled")
    ok(log["resume_done"], "resume uploaded")

    page.set_content(STUBBORN)
    log = {"filled": [], "todo": [], "unmatched": [], "skipped": [], "resume_done": False}
    A.fill_frame(page.main_frame, ans, {}, files, log)
    page.wait_for_timeout(300)
    ok(any(q == "First Name *" for q, _ in log["todo"]), "a field the form keeps clearing is left for you")
    b.close()

# Like Flagship's Greenhouse form: two upload boxes both labelled "Attach" (resume, then cover letter) with
# Dropbox / Google Drive buttons, an Employment block, an Education block, and an availability question.
GH = """<form>
<div class="field"><div class="label">Resume/CV*</div>
  <label>Attach<input type=file id=resume style="display:none"></label><button type=button>Dropbox</button><button type=button>Google Drive</button></div>
<div class="field"><div class="label">Cover Letter</div>
  <label>Attach<input type=file id=cover_letter style="display:none"></label><button type=button>Dropbox</button><button type=button>Google Drive</button></div>
<h3>Employment</h3>
<label for=co>Company name</label><input id=co>
<label for=ti>Title</label><input id=ti>
<label for=sm>Start date month</label><input id=sm>
<label for=sy>Start date year</label><input id=sy>
<label for=em2>End date month</label><input id=em2>
<label for=ey>End date year</label><input id=ey>
<h3>Education</h3>
<label for=sc>School</label><input id=sc>
<label for=gm>End date month</label><input id=gm>
<label for=gs>Start date year</label><input id=gs>
<label for=gsm>Start date month</label><input id=gsm>
<label for=av>When can you start?</label><input id=av>
</form>"""
open("cover.pdf", "wb").write(b"%PDF-1.4\n%cover\n")
with sync_playwright() as p:
    b = p.chromium.launch()
    page = b.new_page()
    page.set_content(GH)
    log = {"filled": [], "todo": [], "unmatched": [], "skipped": [], "resume_done": False}
    A.fill_frame(page.main_frame, ans, {}, {"resume": os.path.abspath("resume.pdf"), "cover": os.path.abspath("cover.pdf")}, log)
    names = lambda sel: page.evaluate(f"document.querySelector('{sel}').files.length && document.querySelector('{sel}').files[0].name")
    ok(names("#resume") == "resume.pdf" and names("#cover_letter") == "cover.pdf", "resume and cover letter each go in their own 'Attach' box")
    v = {i: page.input_value(f"#{i}") for i in ("co", "ti", "sm", "sy", "em2", "ey", "sc", "gm", "av")}
    ok((v["co"], v["ti"]) == ("Acme", "Software Engineer"), "Employment: company and title from your most recent job")
    ok((v["sm"], v["sy"], v["em2"], v["ey"]) == ("September", "2025", "August", "2026"), "Employment dates from your job's dates, not your availability")
    ok(v["gm"] == "May", "Education end month is your graduation month")
    ok(page.input_value("#gs") == ans["education"]["start_year"], "Education start year from your answers")
    ok(page.input_value("#gsm") == "" and any(q == "Start date month" for q, _ in log["todo"]), "a date your answers don't have is left for you")
    ok(v["av"] == ans["availability"]["earliest_start"], "availability question still gets your start date")
    ok(not any("Dropbox" in str(x) or "Google Drive" in str(x) for x in log["todo"] + log["unmatched"]), "Dropbox / Google Drive buttons ignored")
    b.close()

# degree dropdowns: "Master of Science" means "Master's Degree", never an MBA
GH_DEGREES = ["Associate's Degree", "Bachelor's Degree", "Master's Degree", "Master of Business Administration (M.B.A.)",
              "Doctor of Philosophy (Ph.D.)", "Other"]
ok(A.pick_option("Master of Science", GH_DEGREES) == "Master's Degree", "Master of Science -> Master's Degree (not MBA)")
ok(A.pick_option("Master of Science", GH_DEGREES + ["Master of Science (M.S.)"]) == "Master of Science (M.S.)", "the exact degree wins when it's listed")
ok(A.pick_option("Bachelor of Technology", GH_DEGREES) == "Bachelor's Degree", "Bachelor of Technology -> Bachelor's Degree")
LEVELS = ["High School", "College - Associate", "College - Bachelor of Arts", "College - Bachelor of Science", "Graduate - Master's"]
ok(A.pick_option("Bachelor's Degree", LEVELS) == "College - Bachelor of Science" and A.pick_option("Bachelor of Technology", LEVELS)
   == "College - Bachelor of Science", "a B.Tech is a Bachelor of Science on a list that splits Arts / Science, never Arts")

# a phone box with its own country-code picker gets the number without +1; a plain one gets the full number
PHONES = """<div><button type=button aria-label="Country">🇺🇸 +1</button><label for=p1>Phone</label><input id=p1 type=tel></div>
<hr><div><label for=p2>Mobile phone number</label><input id=p2 type=tel></div>"""
with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_page(); page.set_content(PHONES)
    log = {"filled": [], "todo": [], "unmatched": [], "skipped": [], "resume_done": True}
    A.fill_frame(page.main_frame, ans, {}, {"resume": None, "cover": None}, log)
    ok(page.input_value("#p1") == ans["personal"]["phone_digits"], "phone next to a country-code picker: digits only, no +1")
    ok(page.input_value("#p2") == ans["personal"]["phone"], "phone box on its own: full number with +1")
    b.close()

# Lever-style: a location box that needs a suggestion picked, "current company" while you're a student, internship term
LEVER = """<label for=loc>Current location ✱</label><input id=loc name=location required>
<div id=dd></div><input type=hidden name=selectedLocation id=sel>
<script>document.getElementById('loc').addEventListener('input', e => {
  document.getElementById('dd').innerHTML = e.target.value.length > 3 ? '<div class="dropdown-location">San José, Campeche, MEX</div><div class="dropdown-location">San Jose, CA, USA</div>' : '';
  document.querySelectorAll('.dropdown-location').forEach(d => d.onclick = () => { e.target.value = d.innerText; document.getElementById('sel').value = d.innerText; document.getElementById('dd').innerHTML = ''; });
});</script>
<label for=org>Current company</label><input id=org name=org>
<fieldset><legend>Which internship term are you interested in? ✱</legend>
<label><input type=radio name=term value=s>Spring 2027</label><label><input type=radio name=term value=u>Summer 2027</label><label><input type=radio name=term value=b>Both</label></fieldset>"""
with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_page(); page.set_content(LEVER)
    ja = {**ans, "personal": {**ans["personal"], "location": "San Jose, CA"}}
    log = {"filled": [], "todo": [], "unmatched": [], "skipped": [], "resume_done": True}
    A.fill_frame(page.main_frame, ja, {}, {"resume": None, "cover": None}, log)
    page.wait_for_timeout(900)
    ok(page.input_value("#sel") == "San Jose, CA, USA", "location: the matching suggestion is picked (and kept)")
    ok(page.input_value("#org") == "", "current company stays empty while you're a student")
    ok(page.evaluate("document.querySelector('input[name=term]:checked').parentElement.innerText") == "Both", "internship term: Both")
    b.close()

# date ranges and "doesn't apply to me" choices
R = ["Before December 2027", "Between December 2027 and September 2028", "After September 2028"]
ok(A.pick_option("May 2028", R) == R[1] and A.pick_option("May 2027", R) == R[0] and A.pick_option("December 2028", R) == R[2],
   "a graduation date picks its range (before / between / after)")
ok(A.pick_option("May 2028", ["Dec 2027 - Sep 2028", "Oct 2028 or later"]) == "Dec 2027 - Sep 2028"
   and A.pick_option("December 2028", ["Dec 2027 - Sep 2028", "Oct 2028 or later"]) == "Oct 2028 or later", "short ranges and 'or later'")
ok(A.pick_option("No", ["Not Applicable", "Google employee"]) == "Not Applicable", "No with no plain No: Not Applicable")
ok(A.pick_option("No", ["Yes", "No", "Not Applicable"]) == "No", "a plain No still wins")
ok(A.pick_option("Male", ["Woman", "Non-binary", "I don't know"]) is None, "no near miss is picked ('Male' is not 'I don't know')")

ok(A.pick_option("May 2028", ["Summer 2027", "Winter 2027", "Summer 2028", "Winter 2028"]) == "Summer 2028",
   "no Spring on the list: May 2028 is the nearest term, Summer 2028")
ok(A.pick_option("October 2028", ["Summer 2028", "Winter 2028"]) is None, "no term close enough: nothing picked")
