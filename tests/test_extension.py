import os
JH = os.environ.get("JH_TEST_DIR", os.getcwd())
os.chdir(JH)
import sys, json, threading, http.client, tempfile
sys.path.insert(0, JH)
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from playwright.sync_api import sync_playwright
import apply as A
import dashboard as D
import extension_api as X
import ledger
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)
EXT = Path(__file__).resolve().parent.parent / "extension"  # the real extension folder (no personal data in it)

FORM = """<!doctype html><title>Apply</title><form id=f onsubmit="event.preventDefault(); document.body.innerHTML = '<h1>Thank you for applying!</h1>'">
<label for=fn>First Name *</label><input id=fn name=first_name required>
<label for=ln>Last Name *</label><input id=ln name=last_name required>
<label for=em>Email *</label><input id=em name=email type=email required>
<label for=ph>Phone</label><input id=ph name=phone type=tel>
<label for=cv>Resume/CV *</label><input id=cv name=resume type=file accept=".pdf,.doc,.docx" required>
<label for=au>Are you legally authorized to work in the United States? *</label>
<select id=au name=auth required><option value="">Select...</option><option value=y>Yes</option><option value=n>No</option></select>
<fieldset><legend>Will you now or in the future require sponsorship for employment visa status? *</legend>
<label><input type=radio name=spons value=yes> Yes</label><label><input type=radio name=spons value=no> No</label></fieldset>
<label for=fav>What is your favorite color? *</label><input id=fav name=fav required>
<label><input type=checkbox name=consent required> I agree to the privacy policy</label>
<button type=submit>Submit application</button></form>"""

# 1. the extension carries apply.py's scanner word for word
ok((EXT / "scan.js").read_text() == X.scan_js(), "extension/scan.js matches apply.py's form scanner (run `python extension_api.py build` after changing it)")
man = json.loads((EXT / "manifest.json").read_text())
ok(man["manifest_version"] == 3 and "http://127.0.0.1/*" in man["host_permissions"] and "<all_urls>" not in man["host_permissions"],
   "manifest: talks to this Mac and the known application sites only, not every website")

# 2. the extension's plan makes the same choices automatic applying makes
answers = __import__("tomllib").loads(Path("answers.toml").read_text())
ctx_job = {"why_company": "", "cover_letter_text": "", "preferred_office": "", "preferred_office_fallback": "", "has_cover": False}
pdf = Path(tempfile.mkdtemp()) / "Test_Person_Resume.pdf"
pdf.write_bytes(b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n")
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(); pg.set_content(FORM)
    log = {"filled": [], "todo": [], "skipped": [], "unmatched": [], "resume_done": False}
    A.fill_frame(pg.main_frame, answers, ctx_job, {"resume": str(pdf), "cover": None}, log)
    auto = {(q, a) for q, a in log["filled"] if a != pdf.name}
    pg2 = b.new_page(); pg2.set_content(FORM)
    plan = A.plan_answers(A.scan(pg2.main_frame), answers, ctx_job)
    planned = {(s["label"], s["value"]) for s in plan["steps"] if s["do"] != "upload"}
    ok(auto and planned == auto, f"plan_answers picks what fill_frame fills ({len(planned)} answers)"
       + ("" if planned == auto else f": only plan {planned - auto}, only fill {auto - planned}"))
    ok([s["file"] for s in plan["steps"] if s["do"] == "upload"] == ["resume"], "...the resume goes in the resume box")
    ok(any("favorite color" in q for q in plan["unmatched"]) and not any("privacy" in s["label"].lower() for s in plan["steps"]),
       "...a question your answers don't cover is left for you, and the consent box is never ticked for you")
    b.close()

# 3. the dashboard: the extension's requests need the key, on this Mac only
key = D.dashboard_key()


def serve(handler, remote=False):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    srv.remote = remote
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv.server_address[1]


mac, phone = serve(D.H), serve(D.H, remote=True)


def req(port, path, body=None, k=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    c.request("POST", path, json.dumps(body or {}), {"Content-Type": "application/json", **({"X-JH-Key": k} if k else {})})
    r = c.getresponse()
    return r.status, r.read()


ok(req(mac, "/api/ext/hello")[0] == 403 and req(mac, "/api/ext/hello", k="wrong")[0] == 403, "extension API without the right key: refused")
ok(req(phone, "/api/ext/hello", k=key)[0] == 403, "...and refused over Tailscale even with the key (this Mac only)")
ok(req(mac, "/api/ext/hello", k=key)[0] == 200, "...with the key on this Mac: answered")


NEW_FORM = """<!doctype html><title>Data Intern - Newco</title><h1>Data Intern</h1><p>Newco builds data tools. Python, SQL.</p>
<form><label for=fn>First Name</label><input id=fn name=first_name><label for=cv>Resume/CV</label><input id=cv name=resume type=file>
<label for=cl>Cover Letter</label><input id=cl name=cover_letter type=file><button type=submit>Submit</button></form>"""
YC_PAGE = """<!doctype html><title>Acme | Work at a Startup</title><h1>Software Engineer Intern at Acme</h1><p>Acme builds robots. San Francisco.</p>
<div role=dialog><p>Why are you a good fit for Acme?</p><textarea id=note rows=6 style="width:400px"></textarea><button>Send</button></div>"""


# SmartRecruiters: a description page whose "I'm interested" leads to a form made of web components (fields in shadow roots)
SR_PAGE = """<!doctype html><title>Wellco</title><h1>Software Engineer Internship</h1><p>Des Moines, IA. Python.</p>
<a id=go href="/sr/form">I'm interested</a>"""
SR_FORM = """<!doctype html><title>Easy apply - Software Engineer Internship - Wellco</title><script>
class SplInput extends HTMLElement { connectedCallback() { if (this.shadowRoot) return; const r = this.attachShadow({mode: 'open'});
  r.innerHTML = `<label for="${this.id}">${this.getAttribute('label')}${this.hasAttribute('required') ? '*' : ''}</label>`
    + `<input id="${this.id}" type="${this.getAttribute('type') || 'text'}">`; } }
class SplDrop extends HTMLElement { connectedCallback() { if (this.shadowRoot) return; const r = this.attachShadow({mode: 'open'});
  r.innerHTML = '<label for="f1">Choose a file or drop it here</label><input id="f1" type="file">'; } }
customElements.define('spl-input', SplInput); customElements.define('spl-dropzone', SplDrop);
</script><h2>Personal information</h2>
<spl-input id="first-name-input" label="First name" required></spl-input><spl-input id="last-name-input" label="Last name" required></spl-input>
<spl-input id="email-input" label="Email" type="email" required></spl-input>
<h3>Resume *</h3><spl-dropzone data-test="resume-upload"></spl-dropzone><button>Next</button>"""
SHADOW = lambda pg, host, prop="value": pg.evaluate(f"() => {{ const i = document.querySelector('{host}').shadowRoot.querySelector('input');"
                                                    f" return '{prop}' === 'file' ? (i.files[0] || {{}}).name || '' : i.value; }}")


# Oracle-style: the first step of the form asks only for your email (and has a password box Job Hunter never types in)
EMAIL_STEP = """<!doctype html><title>Apply</title><h2>2027 - Americas - Engineering - Summer Analyst</h2>
<label for=em>Email Address *</label><input id=em type=email><label for=pw>Password</label><input id=pw type=password>
<button>Next</button>"""
GS_PAGE = """<!doctype html><title>Summer Analyst | Goldco</title><h1>2027 - Americas - Engineering - Summer Analyst</h1>
<input type=search placeholder="Search jobs"><a id=go href="http://localhost:{port}/oracle/job/55/apply/section/1">Apply</a>"""


# Oracle-style address block: slow lists, Tab picks the highlighted first choice, an address box with its own
# suggestions, state codes, "Seattle, Kitsap" before "Seattle, King", and fields re-drawn once a country is picked
ORACLE_FORM = """<!doctype html><title>Apply - 2027 Summer Analyst Engineering</title><h2>2027 Summer Analyst Engineering</h2>
<div id=phone></div><div><label id=corl>Country of residence *</label><div id=cor role=combobox tabindex=0 aria-labelledby=corl style="min-height:22px;border:1px solid #999"></div></div>
<div id=box></div><script>
const COUNTRIES = ["Afghanistan", "Albania", "Canada", "India", "United Kingdom", "United States", "United States Minor Outlying Islands"];
const STATES = ["AK", "AL", "AZ", "CA", "NY", "WA", "WV"];
const CITIES = ["Seattle, Kitsap, WA", "Seattle, King, WA", "Seaview, Pacific, WA"];
function combo(input, all, delay, typed, grid) {  // grid: Oracle's aria-haspopup="grid" lists of rows and cells
  const list = document.createElement('div'); list.id = input.id + '-list'; list.setAttribute('role', grid ? 'grid' : 'listbox');
  if (grid) input.setAttribute('aria-haspopup', 'grid');
  list.style.cssText = 'position:absolute;background:#fff;border:1px solid #999;display:none'; input.after(list);
  input.setAttribute('aria-controls', list.id);
  const show = () => setTimeout(() => { const q = (input.value || '').toLowerCase();
    const opts = all.filter(o => !typed || !q || o.toLowerCase().includes(q));
    list.innerHTML = opts.map(o => grid ? '<div role=row style="padding:4px"><div role=gridcell>' + o + '</div></div>'
                                        : '<div role=option style="padding:4px">' + o + '</div>').join(''); list.style.display = opts.length ? 'block' : 'none';
    [...list.children].forEach(c => c.addEventListener('click', () => { input.value = c.textContent; list.style.display = 'none'; input.dispatchEvent(new Event('picked', {bubbles: true})); }));
  }, delay);
  input.addEventListener('click', show); input.addEventListener('input', show);
  input.addEventListener('keydown', e => { if (e.key === 'Tab' && list.style.display === 'block') { input.value = list.children[0].textContent; list.style.display = 'none'; input.dispatchEvent(new Event('picked', {bubbles: true})); } });
  input.addEventListener('focusout', () => setTimeout(() => list.style.display = 'none', 100));
}
function field(id, label) { return '<div><label for=' + id + '>' + label + ' *</label><input id=' + id + ' role=combobox autocomplete=off></div>'; }
function address() {  // re-drawn whenever a country is picked, like Oracle's
  document.getElementById('addr').innerHTML = '<div><label for=a1>Address Line 1 *</label><input id=a1 autocomplete=off></div>'
    + field('state', 'State') + field('city', 'City') + field('county', 'County');
  const a1 = document.getElementById('a1'); combo(a1, ["4262 8TH AVE NE, NAPLES, FLORIDA", "4262 8TH AVE NE, RICE, MINNESOTA"], 300, false);
  combo(document.getElementById('state'), STATES, 400, false); combo(document.getElementById('city'), CITIES, 700, true);
  combo(document.getElementById('county'), ["King", "Kitsap", "Pierce"], 300, false);
}
function vlist(btn, all) {  // a long list that draws only the rows on screen, and isn't typed into (Oracle's country list)
  const list = document.createElement('div'); list.id = btn.id + '-list'; list.setAttribute('role', 'listbox');
  list.style.cssText = 'position:absolute;background:#fff;border:1px solid #999;height:200px;width:300px;overflow-y:auto;display:none';
  const inner = document.createElement('div'); inner.style.cssText = 'position:relative;height:' + all.length * 25 + 'px'; list.appendChild(inner);
  btn.after(list); btn.setAttribute('aria-controls', list.id);
  const draw = () => { const first = Math.floor(list.scrollTop / 25);
    inner.innerHTML = all.slice(first, first + 9).map((o, i) => '<div role=option style="position:absolute;height:25px;top:' + (first + i) * 25 + 'px">' + o + '</div>').join('');
    [...inner.children].forEach(c => c.addEventListener('click', () => { btn.textContent = c.textContent; list.style.display = 'none'; })); };
  btn.addEventListener('click', () => { list.style.display = 'block'; draw(); }); list.addEventListener('scroll', draw);
  btn.addEventListener('focusout', () => setTimeout(() => list.style.display = 'none', 150));
}
const LONG = Array.from({length: 230}, (_, i) => 'Country ' + String(i).padStart(3, '0')); LONG.splice(220, 0, 'United States');
const CODES = ['+93 (Afghanistan)', '+358 (Aland Islands)', '+1 (American Samoa)', '+44 (United Kingdom)', '+1 (United States)'];
document.getElementById('phone').innerHTML = '<label id=phl for=phn>Phone Number *</label>'
  + '<input id=pcc role=combobox aria-labelledby=phl placeholder="Country code" autocomplete=off><input id=phn type=tel>';
combo(document.getElementById('pcc'), CODES, 300, true, true);
vlist(document.getElementById('cor'), LONG);
document.getElementById('box').innerHTML = field('country', 'Country') + '<div id=addr></div>';
const c = document.getElementById('country'); combo(c, COUNTRIES, 600, true, true); c.addEventListener('picked', address); address();
</script>"""


class Site(BaseHTTPRequestHandler):
    def do_GET(self):
        data = (NEW_FORM if "/new/" in self.path else YC_PAGE if "/yc/" in self.path else SR_FORM if "/sr/form" in self.path
                else SR_PAGE if "/sr/" in self.path else EMAIL_STEP if "/oracle/" in self.path
                else ORACLE_FORM if "/oracle2/" in self.path
                else GS_PAGE.replace("{port}", str(self.server.server_address[1])) if "/gs/" in self.path else FORM).encode()
        self.send_response(200); self.send_header("Content-Type", "text/html"); self.send_header("Content-Length", str(len(data)))
        self.end_headers(); self.wfile.write(data)

    def log_message(self, *a):
        pass


site = serve(Site)
url = f"http://127.0.0.1:{site}/jobs/123/apply"
f = Path("applications/ext_job"); f.mkdir(parents=True, exist_ok=True)
(f / "Test_Person_Resume.pdf").write_bytes(pdf.read_bytes())
(f / "job.json").write_text(json.dumps({"title": "Software Intern", "company": "Extco", "url": url, "source": "Greenhouse",
                                        "posted": datetime.now(timezone.utc).isoformat()}))
(f / "manifest.json").write_text(json.dumps({"ats_after": 80, "eligibility": "ok", "resume_pdf": "Test_Person_Resume.pdf", "fit": 7}))
ok(X.job_for(url + "?utm_source=x") == f.resolve() or X.job_for(url + "?utm_source=x") == f, "the page you're on is matched to its tailored job folder")

# 4. the real extension in Chromium: fills the form, never submits; "I sent it" records it once
with sync_playwright() as p:
    ctx = p.chromium.launch_persistent_context(tempfile.mkdtemp(), channel="chromium", headless=True,
                                               args=[f"--disable-extensions-except={EXT}", f"--load-extension={EXT}"])
    sw = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
    sw.evaluate("([k, s]) => chrome.storage.local.set({key: k, server: s})", [key, f"http://127.0.0.1:{mac}"])
    page = ctx.new_page(); page.goto(url)
    tab = "async (u) => (await chrome.tabs.query({url: u + '*'}))[0].id"
    r = sw.evaluate(f"async (u) => fill(await ({tab})(u))", url)
    vals = page.evaluate("() => ({fn: fn.value, em: em.value, au: au.selectedOptions[0].text, no: document.querySelector('[name=spons][value=no]').checked,"
                         " files: cv.files.length, fname: cv.files[0] && cv.files[0].name, consent: document.querySelector('[name=consent]').checked,"
                         " fav: fav.value, sent: !document.getElementById('f')})")
    ok(not r.get("error") and vals["fn"] == "Test" and vals["em"] == "test@example.com" and vals["au"] == "Yes" and vals["no"],
       f"extension filled the form in the browser from your answers ({len(r.get('filled', []))} fields)" + (f": {r.get('error')}" if r.get("error") else ""))
    ok(vals["files"] == 1 and vals["fname"] == "Test_Person_Resume.pdf", "...and attached the tailored resume")
    ok(not vals["sent"] and not vals["consent"] and not vals["fav"], "...but didn't submit, didn't tick the consent box, didn't guess the unknown question")
    ok(r.get("left", 0) >= 2, f"...the required ones left are marked for you ({r.get('left')})")
    import auto_apply as AA
    asked = []
    AA.ask_claude = lambda folder, job, qs, *a, **k: (asked.extend(qs), {q["q"]: "Blue" for q in qs if "color" in q["q"]})[1]
    c = sw.evaluate(f"async (u) => askClaude(await ({tab})(u))", url)
    ok(c.get("answers") == 1 and page.input_value("#fav") == "Blue" and not page.is_checked("[name=consent]"),
       "Ask Claude for the rest: its answer goes in (marked for you to check); the consent box stays yours")
    ok(asked and not any("sponsorship" in q["q"] or "privacy" in q["q"].lower() for q in asked),
       "...only the questions still empty are sent to Claude, never the consent box")
    page.check("[name=consent]"); page.click("button[type=submit]")
    page.wait_for_selector("text=Thank you for applying")
    s = sw.evaluate(f"async (u) => iSentIt(await ({tab})(u))", url)
    e = ledger.has_applied("Extco", "Software Intern", url)
    ok(s.get("ok") and s.get("confirmed") and e and e.get("by") == "you", "I sent it: in the ledger as sent by you, confirmation seen")
    sent = json.loads((f / "answers_submitted.json").read_text()) if (f / "answers_submitted.json").exists() else {}
    ok(any(r_["a"] == "Blue" for r_ in sent.get("answers", [])), "...what you typed yourself is in the record of what was sent")
    page.goto(url)
    again = sw.evaluate(f"async (u) => fill(await ({tab})(u))", url)
    ok("already" in (again.get("blocked") or ""), f"the same job again: not filled, it was already sent ({again.get('blocked')})")

    # a page with no resume yet: checked, tailored in the background (a bar on the page), then filled with both files
    import import_jobs as I, tailor as T, fetch_jobs as F
    new_url = f"http://127.0.0.1:{site}/new/77"
    made = threading.Event()
    def fake_tailor(jobs=None, model=None):
        nf = T.folder_for(jobs[0]); nf.mkdir(parents=True, exist_ok=True)
        (nf / "job.json").write_text(json.dumps(jobs[0]))
        (nf / "Test_Person_Newco_Resume.pdf").write_bytes(pdf.read_bytes())
        (nf / "Test_Person_Newco_Cover_Letter.pdf").write_bytes(pdf.read_bytes())
        (nf / "manifest.json").write_text(json.dumps({"eligibility": "ok", "resume_pdf": "Test_Person_Newco_Resume.pdf",
                                                      "cover_letter_pdf": "Test_Person_Newco_Cover_Letter.pdf", "ats_after": 80}))
        made.wait(20)  # still "tailoring" until the test lets it finish
        return [nf]
    I.resolve = lambda url, hint=None: F.job("Your link", "Newco", "Data Intern", "Boston, MA", url,
                                             datetime.now(timezone.utc), "Newco builds data tools. Python, SQL. CPT welcome.")
    T.main = fake_tailor
    page.goto(new_url)
    first = sw.evaluate(f"async (u) => apply(await ({tab})(u))", new_url)
    ok((first.get("preparing") or {}).get("state") == "tailoring", f"no resume for this page yet: it's tailored first, nothing filled meanwhile ({first})")
    page.wait_for_selector("text=tailoring your resume", timeout=5000)
    ok(page.input_value("#fn") == "", "...a bar on the page says it's tailoring, and the form stays empty until the resume is ready")
    made.set()
    import time
    for _ in range(40):
        st = sw.evaluate(f"async (u) => prepStatus(await ({tab})(u))", new_url)
        if st.get("state") != "tailoring":
            break
        time.sleep(0.5)
    files = page.evaluate("() => [cv.files[0] && cv.files[0].name, cl.files[0] && cl.files[0].name]")
    ok(st.get("state") == "filled" and page.input_value("#fn") == "Test" and files == ["Test_Person_Newco_Resume.pdf", "Test_Person_Newco_Cover_Letter.pdf"],
       f"...when it's ready the page fills itself, with the tailored resume and cover letter attached ({st.get('attached')})")

    # a YC job: Claude writes the note from the page and your bank, it goes in the box; you send it
    yc_url = f"http://127.0.0.1:{site}/yc/acme/1"
    X.ask_yc = lambda f_, prompt, shot: (json.dumps({"company": "Acme", "title": "Software Engineer Intern", "location": "San Francisco, CA",
                                                     "note": "I build things that run unattended."}), "")
    page.goto(yc_url)
    y = sw.evaluate(f"async (u) => yc(await ({tab})(u))", yc_url)
    ok(y.get("yc") and page.input_value("#note") == "I build things that run unattended.", f"YC: Claude's note goes in the application box ({y.get('error') or y.get('blocked') or 'ok'})")
    ok(any((d / "note.txt").exists() and (d / "jd.txt").exists() for d in Path("applications").glob("yc_*")),
       "...and is kept in the job's folder with the page")

    # SmartRecruiters: the description page has no form; once you click I'm interested, the form is filled by itself
    sr_url = f"http://127.0.0.1:{site}/sr/wellco/744"
    sf = Path("applications/sr_job"); sf.mkdir(parents=True, exist_ok=True)
    (sf / "Test_Person_Wellco_Resume.pdf").write_bytes(pdf.read_bytes())
    (sf / "job.json").write_text(json.dumps({"title": "Software Engineer Internship", "company": "Wellco", "url": sr_url,
                                             "source": "SmartRecruiters", "posted": datetime.now(timezone.utc).isoformat()}))
    (sf / "manifest.json").write_text(json.dumps({"eligibility": "ok", "resume_pdf": "Test_Person_Wellco_Resume.pdf", "ats_after": 80}))
    page.goto(sr_url)
    w = sw.evaluate(f"async (u) => apply(await ({tab})(u))", sr_url)
    ok(w.get("waiting") and (w.get("job") or {}).get("folder") == "sr_job", f"description page: the job is found and it waits for the form ({w})")
    page.click("#go")  # you click I'm interested: the form page opens in this tab
    for _ in range(60):  # one field at a time now: wait for the last one
        if SHADOW(page, "#email-input") and SHADOW(page, "spl-dropzone", "file"):
            break
        page.wait_for_timeout(500)
    ok(SHADOW(page, "#first-name-input") == "Test" and SHADOW(page, "#email-input") == "test@example.com",
       "...the form opens and is filled by itself, inside the site's web components (shadow DOM)")
    ok(SHADOW(page, "spl-dropzone", "file") == "Test_Person_Wellco_Resume.pdf", "...with the tailored resume in the component's upload box")

    # the posting on one site, its form on another (Goldman Sachs -> Oracle): the email-only first step is filled,
    # the password box never; Chrome hasn't let it into the new site yet, so the icon says Fill until you click it
    gs_url = f"http://127.0.0.1:{site}/gs/roles/55"
    gf = Path("applications/gs_job"); gf.mkdir(parents=True, exist_ok=True)
    (gf / "Test_Person_Goldco_Resume.pdf").write_bytes(pdf.read_bytes())
    (gf / "job.json").write_text(json.dumps({"title": "2027 - Americas - Engineering - Summer Analyst", "company": "Goldco", "url": gs_url,
                                             "source": "Chrome", "posted": datetime.now(timezone.utc).isoformat()}))
    (gf / "manifest.json").write_text(json.dumps({"eligibility": "ok", "resume_pdf": "Test_Person_Goldco_Resume.pdf", "ats_after": 80}))
    page.goto(gs_url)
    g = sw.evaluate(f"async (u) => apply(await ({tab})(u))", gs_url)
    ok(g.get("waiting") and (g.get("job") or {}).get("folder") == "gs_job", f"a description page with only a search box: it waits for the form ({g})")
    tid = sw.evaluate(f"async (u) => ({tab})(u)", gs_url)  # the same tab once it's on the other site (whose address Chrome hides)
    page.click("#go")
    page.wait_for_load_state("load"); page.wait_for_timeout(4000)
    badge = sw.evaluate("(t) => chrome.action.getBadgeText({tabId: t})", tid)
    ok(badge == "Fill", f"...the form opened on another site Chrome hasn't let it into: the icon says Fill ({badge!r})")
    o_url = page.url
    r_o = sw.evaluate("(t) => chrome.scripting.executeScript({target: {tabId: t}, files: ['scan.js']}).then(() => 'in', e => 'not allowed')", tid)
    ok(r_o == "not allowed", "...(it really can't act on that site until you click the icon: Chrome's rule)")
    page_txt = page.evaluate("() => document.title + '\\n' + document.body.innerText")
    pl = X.plan(o_url, "gs_job", [{"frameId": 0, "fields": []}], page=page_txt, check=True)
    ok(pl["job"]["folder"] == "gs_job" and not pl.get("mismatch") and not pl["blocked"],
       "...there, the remembered job is used: the form shows its title")
    other = X.plan(o_url, "sr_job", [{"frameId": 0, "fields": []}], page=page_txt, check=True)
    ok(other.get("mismatch"), "...but a remembered job whose title isn't on the form is never filled in by itself")

    # Oracle's address block, one field at a time: the right country (not the first one Tab would take), the state as a
    # code, Seattle in King County, the street typed but its suggestions left unpicked, and the re-drawn fields filled
    ora_url = f"http://127.0.0.1:{site}/oracle2/job/77/apply"
    of = Path("applications/ora_job"); of.mkdir(parents=True, exist_ok=True)
    (of / "Test_Person_Ora_Resume.pdf").write_bytes(pdf.read_bytes())
    (of / "job.json").write_text(json.dumps({"title": "2027 Summer Analyst Engineering", "company": "Orco", "url": ora_url,
                                             "source": "Chrome", "posted": datetime.now(timezone.utc).isoformat()}))
    (of / "manifest.json").write_text(json.dumps({"eligibility": "ok", "resume_pdf": "Test_Person_Ora_Resume.pdf", "ats_after": 80}))
    page.goto(ora_url)
    o = sw.evaluate(f"async (u) => apply(await ({tab})(u))", ora_url)
    got = page.evaluate("() => ({country: country.value, a1: a1.value, state: state.value, city: city.value, county: county.value})")
    street = answers["address"]["seattle"]["street_address"]
    ok(got["country"] == "United States", f"Oracle-style: the country is United States, never the first choice Tab would take ({got['country']!r})")
    ok(got["state"] == "WA" and got["county"] == "King", f"...state picked as its code, county King ({got['state']!r}, {got['county']!r})")
    ok(got["city"] == "Seattle, King, WA", f"...Seattle in King County, not Kitsap ({got['city']!r})")
    ok(got["a1"] == street, f"...the street typed, its own suggestions closed unpicked ({got['a1']!r})")
    ph = page.evaluate("() => ({code: pcc.value, num: phn.value, res: cor.textContent})")
    ok(ph["code"] == "+1 (United States)" and ph["num"] == answers["personal"]["phone_digits"],
       f"...the phone's country-code dropdown gets +1 (United States), the number box the digits ({ph['code']!r}, {ph['num']!r})")
    ok(ph["res"] == "United States", f"...a 230-country list that draws only what's on screen is scrolled until United States shows ({ph['res']!r})")
    ok(not page.evaluate("() => [...document.querySelectorAll('[role=listbox]')].some(l => l.style.display === 'block')"),
       f"...and no list left open at the end ({o.get('error') or len(o.get('filled', []))} filled)")

    # a field it can't fill goes in the fill report (how it's built, never your answers) for the next fix
    sw.evaluate(f"async (u) => runSteps(await ({tab})(u), [{{frameId: 0, steps: [{{id: 'jh999', do: 'combobox', label: 'Ghost field', value: 'x'}}]}}], 'ora_job', 'filled')", ora_url)
    page.wait_for_timeout(1500)
    rep = json.loads((of / "ext_report.json").read_text()) if (of / "ext_report.json").exists() else []
    ok(rep and any(q == "Ghost field" for q, _ in rep[-1]["failed"]) and rep[-1]["url"] == ora_url,
       "a field it couldn't fill is saved in the job's fill report (ext_report.json)")

    # Quick fill: no tailoring; your answers and your general resume from the extension's Settings
    import base64 as _b64
    sw.evaluate("(b) => chrome.storage.local.set({base: {name: 'Test_Person_General.pdf', b64: b}})", _b64.b64encode(pdf.read_bytes()).decode())
    q_url = f"http://127.0.0.1:{site}/new/quick-99"
    T.main = lambda *a, **k: (_ for _ in ()).throw(AssertionError("Quick fill must not tailor"))
    page.goto(q_url)
    q = sw.evaluate(f"async (u) => quick(await ({tab})(u))", q_url)
    qf = [d for d in Path("applications").glob("quick_*")]
    ok(q.get("quick") and page.input_value("#fn") == "Test" and page.evaluate("() => cv.files[0] && cv.files[0].name") == "Test_Person_General.pdf",
       f"Quick fill: filled right away with your general resume, nothing tailored ({q.get('error') or q.get('blocked') or q.get('filled')}"
       f" fn={page.input_value('#fn')!r} cv={page.evaluate('() => cv.files[0] && cv.files[0].name')!r})")
    ok(qf and (qf[0] / "job.json").exists() and not page.evaluate("() => cl.files.length"),
       "...the job gets a folder of its own (so I sent it records it), and no cover letter is guessed")
    ctx.close()

# automatic applying reads web-component forms too (Playwright reaches into shadow roots by data-jh)
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(); pg.set_content(SR_FORM); pg.wait_for_timeout(200)
    log = {"filled": [], "todo": [], "skipped": [], "unmatched": [], "resume_done": False}
    A.fill_frame(pg.main_frame, answers, ctx_job, {"resume": str(pdf), "cover": None}, log)
    ok(SHADOW(pg, "#last-name-input") == "Person" and SHADOW(pg, "spl-dropzone", "file") == pdf.name,
       f"fill_frame fills fields and uploads inside web components ({len(log['filled'])} filled)")
    b.close()

# a short first step (email only) is a form; a password box is never filled; account sites don't block your own applying
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(); pg.set_content(EMAIL_STEP)
    steps = A.plan_answers(A.scan(pg.main_frame), answers, ctx_job)["steps"]
    ok([s["value"] for s in steps] == ["test@example.com"], f"email-only step: the email is planned, the password never ({[s['label'] for s in steps]})")
    b.close()
import import_jobs as I2, fetch_jobs as F2
I2.resolve = lambda url, hint=None: F2.job("Your link", "Goldco", "Summer Analyst", "New York, NY", url, datetime.now(timezone.utc), "Python. CPT ok.")
T2 = __import__("tailor"); T2.main = lambda *a, **k: []
st = X.prepare("https://hdpc.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/X/job/9/apply/section/1", "Apply", "")
ok(st["state"] == "tailoring", f"an Oracle (account) site isn't blocked for your own applying in Chrome ({st.get('why') or st['state']})")
ok(X.clean_name({"title": "Summer Analyst<!-- --> | Goldman Sachs", "company": "higher.gs.com"}) == {"title": "Summer Analyst", "company": "Goldman Sachs"},
   "a plain page's title gives the job and company (\"Summer Analyst | Goldman Sachs\", not the site's address)")
ok(X.by_title("Software Engineer Internship here") is None, "a page is matched to a tailored job only by that job's own title")

# a B.Tech is your highest completed degree, the MS the one you're pursuing
LEVELS = ["High School", "College - Bachelor of Arts", "College - Bachelor of Science", "Graduate - Master's"]
ok(A.pick_option(A.answer_for("What's your highest level of education completed?", answers, {})[1], LEVELS) == "College - Bachelor of Science",
   "highest level completed: your Bachelor's, as Bachelor of Science (never Arts)")

# your choice (2026-12-07): every resume names the AI coding tools you use: Claude Code, OpenAI Codex, GitHub Copilot
import re
SKILL = Path(__file__).resolve().parent.parent / "skill" / "jd-resume-tailor"
if (SKILL / "references" / "master-resume-bank.md").exists():  # your own bank (the kit ships a template instead)
    bank, rules = (SKILL / "references" / "master-resume-bank.md").read_text(), (SKILL / "SKILL.md").read_text()
    ai_row = next((l for l in bank.splitlines() if l.startswith("| AI-assisted development")), "")
    ok(all(t in ai_row for t in ("Claude Code", "OpenAI Codex", "GitHub Copilot", "AI coding agents")) and "every resume" in ai_row,
       "the bank's skills list names Claude Code, OpenAI Codex, GitHub Copilot and AI coding agents, for every resume")
    ok("AI coding tools are on every resume" in rules and "Never name Claude" not in rules and "Never name Claude" not in bank,
       "the skill puts them on every resume (the old never-name-Claude rule is gone)")

# "Apply anyway" for a posting older than max_age_days: your tap lifts the age rule for that one job, nothing else
from datetime import timedelta
import progress
old_when = datetime.now(timezone.utc) - timedelta(days=200)
given = []
T2.main = lambda jobs=None, **k: given.extend(jobs or []) or []
I2.resolve = lambda url, hint=None: F2.job("Your link", "Oldco", "Research Fellow", "San Francisco, CA", url, old_when, "Python. CPT welcome.")
old_url = "https://job-boards.greenhouse.io/oldco/jobs/123"
st = X.prepare(old_url, "Research Fellow", "")
ok(st["state"] == "blocked" and st.get("old") and "days ago" in st.get("why", ""), f"an old posting is stopped for its age, and can be applied to anyway ({st})")
ok(X.allow_old(old_url) == {"ok": True}, "...Apply anyway is taken for it")
st = X.prepare(old_url, "Research Fellow", "")
import time
for _ in range(20):
    if given:
        break
    time.sleep(0.1)
ok(st["state"] == "tailoring" and given and given[0].get("age_override"), "...then it's tailored, marked as your choice (age_override)")
ok(any("applying anyway" in e.get("msg", "") for e in progress.feed()[0][-5:]), "...and the activity feed says so")

I2.resolve = lambda url, hint=None: F2.job("Your link", "Govco", "Research Intern", "Washington, DC", url, old_when,
                                           "U.S. citizenship required. Active security clearance.")
bad_url = "https://job-boards.greenhouse.io/govco/jobs/9"
st = X.prepare(bad_url, "Research Intern", "")
ok(st["state"] == "blocked" and not st.get("old"), f"old AND not eligible: no Apply anyway, your other rules still stop it ({st.get('why')})")
try:
    X.allow_old(bad_url); ok(False, "...and asking anyway is refused")
except ValueError:
    ok(True, "...and asking anyway is refused")

# a job whose resume is already made: the form is stopped for its age, Apply anyway lifts it for that folder only
of = Path("applications/old_job"); of.mkdir(parents=True, exist_ok=True)
(of / "Test_Person_Oldco_Resume.pdf").write_bytes(pdf.read_bytes())
of_url = "https://job-boards.greenhouse.io/oldco/jobs/456"
(of / "job.json").write_text(json.dumps({"title": "Safety Fellow", "company": "Oldco2", "url": of_url, "source": "Greenhouse",
                                         "posted": old_when.isoformat()}))
(of / "manifest.json").write_text(json.dumps({"eligibility": "ok", "resume_pdf": "Test_Person_Oldco_Resume.pdf", "ats_after": 80}))
pl = X.plan(of_url, "old_job", [])
ok(pl["blocked"] and pl.get("old"), f"a made resume for an old posting: the form isn't filled, Apply anyway is offered ({pl['blocked']})")
X.allow_old(of_url, "old_job")
pl = X.plan(of_url, "old_job", [])
ok(not pl["blocked"] and json.loads((of / "job.json").read_text()).get("age_override"), "...after Apply anyway it fills")
(of / "submitted.flag").write_text("x")
pl = X.plan(of_url, "old_job", [])
ok(pl["blocked"] and not pl.get("old"), "...but never twice: once it's sent, no Apply anyway")

src = lambda n: (Path(__file__).resolve().parent.parent / n).read_text()
ok('not j.get("age_override")' in src("tailor.py"), "tailoring honours your Apply anyway")
ok("age_override" not in src("auto_apply.py") and "age_override" not in src("shortlist.py"),
   "unattended runs never use it: they keep skipping postings older than your limit")
bj, pj = src("extension/background.js"), src("extension/popup.js")
ok("Apply anyway" in pj and 'cmd: "allowOld"' in pj and '"allowOld"' in bj and "/api/ext/allow_old" in bj,
   "the popup offers Apply anyway and the extension sends it to Job Hunter")
import re as _re
ok(_re.search(r"BUILD = (\d+)", bj).group(1) == _re.search(r"BUILD = (\d+)", pj).group(1), "popup and background builds match")
