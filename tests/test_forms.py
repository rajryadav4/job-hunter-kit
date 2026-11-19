import os
JH = os.environ.get("JH_TEST_DIR", os.getcwd())
os.chdir(JH)
import json, sys, time, tomllib
sys.path.insert(0, JH)
import apply as A
import memory
from playwright.sync_api import sync_playwright
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)
ans = tomllib.load(open("answers.toml", "rb"))
_, addr = A.address_for({}, {"location": "Boston, MA"}, ans)
ans = {**ans, "personal": {**ans["personal"], **addr}}
open("resume.pdf", "wb").write(b"%PDF-1.4\n%test\n")
new_log = lambda done=True: {"filled": [], "todo": [], "unmatched": [], "skipped": [], "resume_done": done}

# Ashby: each question is a <fieldset> with a plain <label>; every choice has its own <label for> beside its input.
RADIO = lambda q, name, opts: (f'<fieldset><label for="{name}">{q}</label>' + "".join(
    f'<div><span><input type=radio id="{name}-{i}" name="{name}"></span><label for="{name}-{i}">{o}</label></div>'
    for i, o in enumerate(opts)) + "</fieldset>")
CHECKS = lambda q, key, opts: (f'<fieldset><label for="{key}">{q}</label><div><p>Select all that apply.</p></div>' + "".join(
    f'<div><span><input type=checkbox id="{key}-{i}" name="{o}"></span><label for="{key}-{i}">{o}</label></div>'
    for i, o in enumerate(opts)) + "</fieldset>")
ASHBY = "<form>" + "".join([
    RADIO("Race", "race", ["Hispanic or Latino", "White (Not Hispanic or Latino)", "Asian (Not Hispanic or Latino)", "Decline to self-identify"]),
    RADIO("Veteran Status", "vet", ["I identify as one or more of the classifications of protected veteran", "I am not a protected veteran",
                                     "I decline to self-identify for protected veteran status"]),
    RADIO("Will you now or in the future require sponsorship for employment visa status?", "spon", ["Yes", "No"]),
    RADIO("Phone", "sms", ["Yes - I consent to receiving text messages", "No - I do not consent to receiving text messages"]),
    RADIO("Does the posted salary or hourly pay range align with your expectations?", "pay", ["Yes", "No"]),
    RADIO("How did you hear about us?", "src", ["LinkedIn", "Careers Page", "Referral", "Other"]),
    CHECKS("Which programming languages do you have experience using?", "langs", ["JavaScript / TypeScript", "Python", "Java", "C++"]),
    '<label for=dist>If yes, please provide the following information: name of the school district or state agency and your role</label><input id=dist>',
    '<label for=st>State</label><input id=st>',
]) + "</form>"

memory.LEARNED.unlink(missing_ok=True)
memory.learn({"Which programming languages do you have experience using?": {"a": "Python; Java", "type": "checkbox"}},
             {}, {"company": "Somewhere"})
with sync_playwright() as p:
    b = p.chromium.launch()
    page = b.new_page()
    page.set_default_timeout(3000)
    page.set_content(ASHBY)
    log = new_log()
    A.fill_frame(page.main_frame, ans, {}, {"resume": None, "cover": None}, log)
    checked = lambda sel: page.is_checked(sel)
    ok(checked("#race-3"), "Ashby race question: the question is found, Decline to self-identify picked")
    ok(checked("#vet-1"), "Ashby veteran question answered")
    ok(checked("#spon-1"), "a Yes/No question whose choices are just 'Yes' / 'No' is answered")
    ok(checked("#sms-0"), "SMS consent choices under a 'Phone' heading: your SMS answer, not your phone number")
    ok(checked("#pay-0"), "'does the pay range align': your salary_flexible answer (Yes)")
    ok(checked("#src-3"), "no job-board choice: How did you hear falls back to Other")
    ok(checked("#langs-1") and checked("#langs-2") and not checked("#langs-0"),
       "select-all-that-apply: Python and Java ticked from your learned answer")
    ok(page.input_value("#dist") == "", "a long question that mentions 'state' doesn't get your state")
    ok(page.input_value("#st") == ans["personal"]["state"], "a State box does")
    ok(not any("no option matches" in w for _, w in log["todo"]), f"no 'no option matches' left ({log['todo']})")

    # education dates as month + year dropdowns; boxes that state a fact; a consent box left alone
    months = "".join(f"<option>{m.capitalize()}</option>" for m in A.MONTHS)
    years = "".join(f"<option>{y}</option>" for y in range(2030, 2019, -1))
    page.set_content(f"""<form>
<label for=sc>School</label><input id=sc>
<div><label>End Date</label><select id=em><option value="">Month...</option>{months}</select>
  <select id=ey><option value="">Year...</option>{years}</select></div>
<label><input type=checkbox id=still> Still Student?</label>
<label><input type=checkbox id=cur> I currently work here</label>
<label><input type=checkbox id=agree> I agree to the privacy policy</label>
</form>""")
    log = new_log()
    A.fill_frame(page.main_frame, ans, {}, {"resume": None, "cover": None}, log)
    sel = lambda s: page.eval_on_selector(s, "e => e.options[e.selectedIndex].text")
    ok((sel("#em"), sel("#ey")) == ("May", "2028"), f"month and year dropdowns: May / 2028 ({sel('#em')}, {sel('#ey')})")
    ok(checked("#still"), "'Still Student?' is ticked (you're enrolled)")
    ok(not checked("#cur"), "'I currently work here' stays empty (you aren't employed now)")
    ok(not checked("#agree"), "a consent box is never ticked by the form filler")

    # a form that re-draws itself after the resume upload (Ashby reads it and fills the form with what it parsed)
    REDRAW = """<form id=f>
<label for=cv>Resume</label><input type=file id=cv>
<div id=rest><label for=nm>Legal Name</label><input id=nm><label for=em>Email</label><input id=em>
<fieldset><label for="q1">Are you legally authorized to work in the United States?</label>
<div><input type=radio id=q1-0 name=q1><label for=q1-0>Yes</label></div><div><input type=radio id=q1-1 name=q1><label for=q1-1>No</label></div></fieldset></div>
</form>
<script>
document.getElementById('cv').addEventListener('change', () => setTimeout(() => {
  // every input replaced, some values taken from the parsed resume
  const r = document.getElementById('rest');
  r.innerHTML = r.innerHTML;
  document.getElementById('nm').value = 'ALEX J RIVERA';
  document.getElementById('em').value = '';
}, 700));
</script>"""
    page.set_content(REDRAW)
    log = new_log(done=False)
    t = time.time()
    A.fill_frame(page.main_frame, ans, {}, {"resume": os.path.abspath("resume.pdf"), "cover": None}, log)
    took = time.time() - t
    ok(page.input_value("#nm") == ans["personal"]["full_name"], f"after the form re-draws, your name replaces the parsed one ({page.input_value('#nm')!r})")
    ok(page.input_value("#em") == ans["personal"]["email"], "and the emptied email is filled")
    ok(checked("#q1-0"), "a question re-drawn after the upload is still answered")
    ok(took < 15 and not any("Timeout" in w for _, w in log["todo"]), f"no timeouts on re-drawn fields ({took:.0f}s)")

    # a field that disappears and comes back mid-fill is found again by its label, never mixed up with another
    page.set_content("""<form id=f><label for=a>First Name</label><input id=a><label for=b>Last Name</label><input id=b></form>
<script>document.getElementById('a').addEventListener('input', () => { const f = document.getElementById('f');
  if (!window.once) { window.once = 1; setTimeout(() => { f.innerHTML = f.innerHTML; }, 0); } });</script>""")
    log = new_log()
    A.fill_frame(page.main_frame, ans, {}, {"resume": None, "cover": None}, log)
    ok(page.input_value("#b") == ans["personal"]["last_name"], "a re-drawn form: the next field is found again")
    ok(page.input_value("#a") in (ans["personal"]["first_name"], ""), "and nothing goes into the wrong box")

    # Greenhouse: a search-and-pick dropdown with react-select's invisible "required" stand-in under the same label,
    # and a phone box the form reformats once the country is set
    page.set_content("""<form>
<label for=deg>Degree*</label><div class=select__container><div class=select__control>
  <input role=combobox id=deg aria-autocomplete=list></div>
  <input required tabindex="-1" aria-hidden="true" style="opacity:0;width:300px;height:20px" id=proxy></div>
<label for=ph>Phone</label><input id=ph type=tel>
<script>
document.getElementById('ph').addEventListener('change', e => { const d = e.target.value.replace(/\\D/g, '').slice(-10);
  setTimeout(() => { e.target.value = `(${d.slice(0,3)}) ${d.slice(3,6)}-${d.slice(6)}`; }, 50); });
</script></form>""")
    fields = page.evaluate(A.SCAN_JS)
    ok(not any(f["label"] == "Degree*" and f["role"] != "combobox" for f in fields), "the invisible stand-in isn't treated as a field")
    ok(any(f["label"] == "Degree*" and f["role"] == "combobox" and f["required"] for f in fields), "...it marks its dropdown as required")
    import auto_apply
    empty = page.evaluate(auto_apply.EMPTY_REQUIRED_JS)
    ok(any(e["type"] == "combobox" for e in empty), "an empty required dropdown is found for Claude / you")
    log = new_log()
    t = time.time()
    A.fill_frame(page.main_frame, ans, {}, {"resume": None, "cover": None}, log)
    ok(time.time() - t < 10 and not any("Timeout" in w for _, w in log["todo"]), "no timeout on the stand-in")
    ok(not any(q == "Phone" for q, _ in log["todo"]), "a phone number the form reformats isn't 'cleared'")
    ok(A.same_text("(555) 555-0100", "5555550100") and not A.same_text("", "5555550100"), "reformatted text counts as the same")

    # Wing on Greenhouse: react-select dropdowns that filter as you type and pick the first match on Enter
    import html
    RS = lambda i, q, opts: (f'<label for=rs{i}>{q}</label><div class=rs><input role=combobox id=rs{i} aria-autocomplete=list '
                             f'data-opts="{html.escape(json.dumps(opts))}"><span class=shown id=shown{i}></span><div class=menu></div></div>')
    page.set_content("<form>" + "".join([
        RS(1, "What is your current University grade?*", ["Freshman", "Senior", "Incoming Master", "1st year Master", "2nd year Master", "1st year PhD", "Other"]),
        RS(2, "What is your expected graduation month and year?*", ["Before December 2027", "Between December 2027 and September 2028", "After September 2028"]),
        RS(3, "Are you a current or former Alphabet employee, intern, temporary worker, contractor, or vendor (including Google)? If so, please select your most recent Alphabet company affiliation.*",
           ["Not Applicable", "Bet employee (Wing, X, Waymo, Other)", "Google employee", "TVC (Temp, Vendor, Contractor)"]),
        RS(4, "Do you require work authorization?*", ["Yes", "No", "Unknown"]),
        RS(5, "If you require work authorization, what kind? (If you do not require work authorization sponsorship please select Not Applicable.)*",
           ["CPT", "OPT", "H-1B", "TN", "J-1", "Other", "I don't know", "Not Applicable"]),
        RS(6, "Gender", ["Woman", "Non-binary", "I don't know"]),
    ]) + """</form><script>
for (const inp of document.querySelectorAll('input[role=combobox]')) {
  const menu = inp.parentElement.querySelector('.menu'), shown = inp.parentElement.querySelector('.shown');
  const opts = JSON.parse(inp.dataset.opts), pick = o => { shown.textContent = o; inp.value = ''; menu.innerHTML = ''; };
  const draw = () => { menu.innerHTML = ''; for (const o of opts.filter(o => o.toLowerCase().includes(inp.value.toLowerCase()))) {
    const d = document.createElement('div'); d.setAttribute('role', 'option'); d.textContent = o; d.onclick = () => pick(o); menu.appendChild(d); } };
  inp.addEventListener('focus', draw); inp.addEventListener('input', draw);
  inp.addEventListener('blur', () => setTimeout(() => { menu.innerHTML = ''; }, 0));
  inp.addEventListener('keydown', e => { if (e.key === 'Enter') { const f = menu.querySelector('[role=option]'); if (f) pick(f.textContent); } });
}</script>""")
    log = new_log()
    A.fill_frame(page.main_frame, ans, {}, {"resume": None, "cover": None}, log)
    shown = {i: page.inner_text(f"#shown{i}") for i in range(1, 7)}
    ok(shown[1] == "1st year Master", f"University grade: your year, not your school ({shown[1]!r})")
    ok(shown[2] == "Between December 2027 and September 2028", f"graduation May 2028 picks its range ({shown[2]!r})")
    ok(shown[3] == "Not Applicable", f"never worked there: 'Not Applicable' ({shown[3]!r})")
    ok(shown[4] == "Yes" and shown[5] == "CPT", f"work authorization: Yes, and the kind is CPT ({shown[4]!r}, {shown[5]!r})")
    ok(shown[6] == "", f"no matching choice: nothing is picked, Enter isn't pressed ({shown[6]!r})")
    filled = dict(log["filled"])
    ok(all(filled.get(q) == shown[i] for i, q in [(1, "What is your current University grade?*"), (5, "If you require work authorization, what kind? (If you do not require work authorization sponsorship please select Not Applicable.)*")]),
       "the log says exactly what was picked")
    ok("Gender" not in filled and any(q == "Gender" and "Woman" in why for q, why in log["todo"]),
       "an unmatched dropdown is left for you (with its choices), not logged as filled")

    # a form embedded from another site (Greenhouse inside wing.com): the picture before Submit shows all of it
    import threading, base64
    from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
    INNER = "<body style='margin:0'>" + "".join(f"<div style='height:300px;background:rgb(200,{i * 20},80)'>Q{i}<input value='a{i}'></div>" for i in range(10)) + "</body>"
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            port = self.server.server_address[1]
            body = INNER if self.path == "/inner" else (f"<body style='margin:0'><div style='height:900px;background:#ffe'>about the job</div>"
                                                        f"<iframe src='http://localhost:{port}/inner' style='width:800px;height:3000px;border:0'></iframe>"
                                                        "<div style='position:fixed;bottom:0;left:0;width:100%;height:80px;background:rgb(0,0,255)'>"
                                                        "<span style='visibility:visible'>cookies</span></div></body>")
            self.send_response(200); self.send_header("Content-Type", "text/html"); self.end_headers(); self.wfile.write(body.encode())
        def log_message(self, *a): pass
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    page.goto(f"http://127.0.0.1:{srv.server_address[1]}/")
    page.wait_for_timeout(500)
    auto_apply.full_shot(page, "shot.png")
    px = page.evaluate("""async b64 => { const bin = atob(b64), u = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) u[i] = bin.charCodeAt(i);
      const im = await createImageBitmap(new Blob([u], {type: 'image/png'})), c = new OffscreenCanvas(im.width, im.height), g = c.getContext('2d');
      g.drawImage(im, 0, 0); return [im.height, [...g.getImageData(100, 3400, 1, 1).data].slice(0, 3)]; }""",
                       base64.b64encode(open("shot.png", "rb").read()).decode())
    ok(px[0] >= 3800 and px[1] != [255, 255, 255], f"the embedded form below the first screen is in the picture ({px})")
    PX = """async ([b64, pts]) => { const bin = atob(b64), u = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) u[i] = bin.charCodeAt(i);
      const im = await createImageBitmap(new Blob([u], {type: 'image/png'})), c = new OffscreenCanvas(im.width, im.height), g = c.getContext('2d');
      g.drawImage(im, 0, 0); return [im.width, im.height, pts.map(([x, y]) => [...g.getImageData(x, y, 1, 1).data].slice(0, 3))]; }"""
    shot = lambda: base64.b64encode(open("shot.png", "rb").read()).decode()
    vh = page.evaluate("innerHeight")
    w, h, (first, later) = page.evaluate(PX, [shot(), [[100, vh - 40], [100, 2 * vh - 40]]])
    ok(first == [0, 0, 255] and later != [0, 0, 255], f"a fixed cookie bar shows on the first screen only ({first}, {later})")
    hi = b.new_page(viewport={"width": 1200, "height": 900}, device_scale_factor=2)  # a Retina screen
    hi.goto(page.url)
    hi.wait_for_timeout(500)
    auto_apply.full_shot(hi, "shot.png")
    w, h, (mid,) = hi.evaluate(PX, [shot(), [[200, 6800]]])
    ok(w == 2400 and h >= 7600 and mid != [255, 255, 255], f"on a Retina screen too, at its own scale ({w}x{h}, {mid})")
    hi.close()
    srv.shutdown()

    # Duolingo: dropdowns whose <label for> names the group around their button (aria-required on the group, no
    # aria-expanded), a School search box with an invisible twin and a hidden value input, a draft the form wipes after
    # the resume upload, and a page that starts scrolled to the bottom (fields above the screen are real, not traps)
    DROP = lambda qid, q, opts, multi=False: (f'<div><label for="{qid}">{q}<span>*</span></label><div id="{qid}" role="group" aria-required="true">'
        f'<span class=shown></span><button type=button aria-haspopup=listbox aria-controls="{qid}-l" data-multi="{int(multi)}"></button>'
        f'<ul id="{qid}-l" role=listbox hidden>' + "".join(f"<li role=option>{o}</li>" for o in opts) + "</ul></div></div>")
    page.set_content("""<form>
<label for=first_name>First Name<span>*</span></label><input id=first_name required value="FIRST">
<label for=last_name>Last Name<span>*</span></label><input id=last_name required>
<label for=cv>Resume/CV</label><input type=file id=cv>
""".replace("FIRST", ans["personal"]["first_name"]) + DROP("q_grad", "What is your expected graduation timeline?", ["Fall/Winter 2027", "Spring/Summer 2028", "Fall/Winter 2028"]) +
    DROP("q_gender", "How would you describe your gender identity? (mark all that apply)", ["Man", "Non-binary", "Woman"], multi=True) +
    DROP("q_orient", "How would you describe your sexual orientation? (mark all that apply)", ["Asexual", "Heterosexual", "Queer"], multi=True) +
    DROP("q_color", "What is your favorite color?", ["Red", "Blue"]) + """
<fieldset><legend>Education</legend>
<div><label for="edu.school">School<span>*</span></label>
  <div><input type=search id=twin aria-haspopup=listbox style="visibility:hidden">
       <div><input type=search id=school_box><ul id=school_l role=listbox></ul></div></div>
  <input type=hidden id="edu.school" required value=""></div>
""" + DROP("edu.end_month", "End date month", ["April", "May", "June"]) + """
</fieldset><div style="height:3000px"></div></form>
<script>
for (const b of document.querySelectorAll('button[aria-haspopup]')) {
  const l = document.getElementById(b.getAttribute('aria-controls')), shown = b.parentElement.querySelector('.shown');
  b.onclick = () => { l.hidden = !l.hidden; };
  for (const o of l.querySelectorAll('[role=option]')) o.onclick = () => { shown.textContent = o.textContent; if (b.dataset.multi !== '1') l.hidden = true; };
}
const sb = document.getElementById('school_box'), sl = document.getElementById('school_l');
sb.addEventListener('input', () => { sl.innerHTML = '';
  for (const n of ['Example State University East', 'Example State University'].filter(n => sb.value && n.toLowerCase().includes(sb.value.toLowerCase()))) {
    const li = document.createElement('li'); li.setAttribute('role', 'option'); li.textContent = n;
    li.onclick = () => { sb.value = n; document.getElementById('edu.school').value = '42'; sl.innerHTML = ''; }; sl.appendChild(li); } });
document.getElementById('cv').addEventListener('change', () => setTimeout(() => { document.getElementById('first_name').value = ''; }, 1500));
window.scrollTo(0, document.body.scrollHeight);
</script>""")
    scanned = {f["label"]: f for f in page.evaluate(A.SCAN_JS)}
    ok(scanned.get("What is your expected graduation timeline?*", {}).get("required") is True,
       "a dropdown labelled through its group gets its question, and the group's aria-required")
    ok(scanned.get("School*", {}).get("role") == "combobox" and sum(1 for f in scanned.values() if f["label"] == "School*") == 1,
       "a search box that picks from its own list is a dropdown (its invisible twin is left out)")
    ok("First Name*" in scanned and "Last Name*" in scanned, "fields above where the page is scrolled are real fields, not traps")
    log = new_log()
    A.fill_frame(page.main_frame, ans, {}, {"resume": "resume.pdf", "cover": None}, log)
    shown = lambda qid: page.evaluate(f"document.getElementById('{qid}').querySelector('.shown').textContent")
    ok(page.input_value("#last_name") == ans["personal"]["last_name"], "Last Name filled though the page was scrolled to the bottom")
    ok(page.input_value("#first_name") == ans["personal"]["first_name"],
       f"an answer that was already there, wiped by the form after the upload, is put back ({page.input_value('#first_name')!r})")
    ok(shown("q_grad") == "Spring/Summer 2028", f"graduation May 2028 picks Spring/Summer 2028 ({shown('q_grad')!r})")
    ok(shown("q_gender") == "Man" and shown("q_orient") == "Heterosexual",
       f"a 'mark all that apply' list is closed after its pick, so the next one reads its own choices ({shown('q_gender')!r}, {shown('q_orient')!r})")
    ok(page.input_value("#school_box") == "Example State University" and page.evaluate("document.getElementById('edu.school').value") == "42",
       "School: typed, then picked from its list")
    ok(shown("edu.end_month") == "May", f"End date month in the Education block: your graduation month ({shown('edu.end_month')!r})")
    empty = [x["label"] for _, x in auto_apply.scan_empty(page, {q for q, _ in log["filled"]})]
    ok("What is your favorite color?*" in empty, f"an empty dropdown whose group is required is found as still empty ({empty})")
    ok(A.pick_option("January 2028", ["Fall/Winter 2027", "Spring/Summer 2028"]) == "Fall/Winter 2027",
       "January 2028 is the end of the Fall/Winter 2027 term")
    ok(A.pick_option("Male", ["Man", "Woman"]) == "Man", "Male -> Man")

    # date formats a label asks for
    ok(A.date_for("May 27, 2027", {"type": "text", "label": "What is your anticipated start date? (Month/Year)"}) == "May 2027",
       "'(Month/Year)' in the label: May 2027")
    ok(A.date_for("May 27, 2027", {"type": "text", "label": "Start date (MM/YYYY)"}) == "05/2027", "'(MM/YYYY)': 05/2027")
    b.close()
