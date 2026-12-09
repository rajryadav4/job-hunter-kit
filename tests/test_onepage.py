import os
JH = os.environ.get("JH_TEST_DIR", os.getcwd())
if "jh-test-" not in JH:  # it writes applications/: only ever inside run_all.py's temporary copy of the project
    raise SystemExit("Run the tests with: python tests/run_all.py")
os.chdir(JH)
import inspect, json, sys, tomllib
from pathlib import Path
sys.path.insert(0, JH)
import tailor
import webapp
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)
REPO = Path(__file__).resolve().parent.parent
SKILL = REPO / "skill" / "jd-resume-tailor"


def pdf(path, n):
    """A small valid PDF with n blank pages."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>",
            "<< /Type /Pages /Kids [" + " ".join(f"{3 + i} 0 R" for i in range(n)) + f"] /Count {n} >>"]
    objs += ["<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>"] * n
    out, offs = "%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out.encode()))
        out += f"{i} 0 obj\n{o}\nendobj\n"
    x = len(out.encode())
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n" + "".join(f"{o:010d} 00000 n \n" for o in offs)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{x}\n%%EOF\n"
    Path(path).write_bytes(out.encode())


def folder(name, n_pages, **flags):
    f = Path("applications") / name
    f.mkdir(parents=True, exist_ok=True)
    pdf(f / "R.pdf", n_pages)
    (f / "manifest.json").write_text(json.dumps({"eligibility": "ok", "resume_pdf": "R.pdf", "format": "Jake's"}))
    (f / "attempts.txt").write_text("1")
    for k in flags:
        (f / f"{k}.flag").write_text("x")
    return f


# ---- page count
pdf("one.pdf", 1); pdf("two.pdf", 2)
ok(tailor.pages("one.pdf") == 1 and tailor.pages("two.pdf") == 2, "pages: counts a PDF's pages")
ok(tailor.pages("missing.pdf") == 0, "pages: a missing file is 0, not an error")

# ---- a resume over one page is never sent: its manifest is set aside so the job is tailored again
long_, short = folder("acme_swe_intern_long", 2), folder("acme_swe_intern_short", 1)
sent = folder("acme_swe_intern_sent", 2, submitted=True)
ok(tailor.over_one_page(long_) and not tailor.over_one_page(short) and not tailor.over_one_page(sent),
   "over_one_page: a two-page unsent resume, not a one-page one or one already sent")
ok(tailor.retire_long_resume(long_) and not (long_ / "manifest.json").exists()
   and (long_ / "manifest.over_one_page.json").exists() and not (long_ / "attempts.txt").exists(),
   "a two-page resume is set aside (manifest.over_one_page.json) and the job can be tailored again")
ok(not tailor.retire_long_resume(short) and (short / "manifest.json").exists(), "a one-page resume stays as it is")
ok(not tailor.retire_long_resume(sent) and (sent / "manifest.json").exists(), "a resume already sent is left alone")
again = folder("acme_swe_intern_again", 2)
ok(tailor.retire_long_resume(again, retry=False) and (again / "attempts.txt").exists(),
   "a resume that just came out too long keeps its attempt count (no endless retries)")
blocked = Path("applications/acme_blocked"); blocked.mkdir(parents=True, exist_ok=True)
(blocked / "manifest.json").write_text(json.dumps({"eligibility": "blocked"}))
ok(not tailor.retire_long_resume(blocked), "a not-eligible job has no resume to check")

# ---- every path that reuses or sends a resume checks it first
import apply, auto_apply, import_jobs, shortlist, extension_api
ok("retire_long_resume" in inspect.getsource(import_jobs) and "retire_long_resume" in inspect.getsource(shortlist),
   "the apply queue and the top list re-tailor a resume over one page before using it")
ok("retire_long_resume" in inspect.getsource(auto_apply) and "retire_long_resume" in inspect.getsource(apply),
   "applying never uploads a resume over one page")
ok("over_one_page" in inspect.getsource(extension_api.describe), "the browser extension warns about a resume over one page")
src = inspect.getsource(tailor.main)
ok(src.index("retire_long_resume(folder_for(j))") < src.index("plan = ") and "retire_long_resume(folder, retry=False)" in src,
   "tailoring re-does older long resumes and refuses a new one that comes out over a page")
ok("ONE PAGE ONLY" in tailor.PROMPT and "base-resumes" in tailor.PROMPT, "the tailoring prompt asks for one page, from the base resume")

# ---- the skill, the formats and the templates: one page everywhere
if (SKILL / "references" / "base-resumes").exists():  # your own checkout (the kit has its own generic skill and config)
    rules = (SKILL / "SKILL.md").read_text()
    ok("Exactly one page, every format, every time" in rules and "--max-pages 2" not in rules and "up to two pages" not in rules
       and "maximum 2 pages" not in rules, "the resume skill allows one page only, in every format")
    ok("Trevor is the default" in rules and "Start from the base resume" in rules, "Trevor is the default; tailoring starts from the base resume")
    ok("default=1" in (SKILL / "scripts" / "build_resume.py").read_text(), "build_resume.py checks one page unless told otherwise")
    cfg = tomllib.loads((REPO / "config.toml").read_text())
    ok(cfg["resume_formats"]["choose"] == "trevor", "Job Hunter names Trevor, the base resumes' format, for every resume")
    ok("up to 2 pages" not in (REPO / "app.html").read_text(), "the format picker never offers two pages")
    for name in ("swe", "ml", "ds", "cloud"):
        t = SKILL / "references" / "base-resumes" / f"{name}.tex"
        ok(t.exists() and "Professional Summary" in t.read_text() and "github.com/alex" in t.read_text(), f"base resume {name}.tex is there")
    heads = {n: (SKILL / "assets" / f"{n}_resume_template.tex").read_text() for n in ("jake", "pro", "amazon", "trevor")}
    ok(all("alex@example.com}} $|$" in heads[n] for n in ("jake", "pro", "amazon"))
       and "alex@example.com} $|$ \\href{https://linkedin" in heads["trevor"], "every template puts the contact details on one line")

# ---- the dashboard lists the four base resumes, one page only
g = Path("applications/general_summer2027"); g.mkdir(parents=True, exist_ok=True)
for n in ("Software_Engineer_Intern", "ML_AI_Engineer_Intern", "Data_Science_Intern", "Cloud_DevOps_Intern"):
    pdf(g / f"Alex_Rivera_{n}_Summer2027.pdf", 1)
labels = [p["label"] for p in webapp.resumes()["profiles"]]
ok(all(any(x in l for l in labels) for x in ("Software Engineer", "ML / AI", "Data Science", "Cloud / DevOps"))
   and not any("2 pages" in l for l in labels), f"Profile lists the four one-page base resumes ({labels})")

# ---- every tool the JD asks for goes in the Skills lines (Alex, 2026-12-09), even when applying on its own
ok("JD KEYWORDS" in tailor.PROMPT and "added_skill_keywords" in tailor.PROMPT, "the tailoring prompt asks for every JD tool in the Skills lines")
ok("Still put every tool" in inspect.getsource(tailor.main) and "Do not add keywords" not in inspect.getsource(tailor.main),
   "applying on its own (bank-only) still puts the JD's tools in the Skills lines")
blocker = [l for l in inspect.getsource(auto_apply).splitlines() if "only_bank_evidence" in l]
ok(blocker and all("added_skill_keywords" not in l for l in blocker),
   "Skills-line keywords never hold an application back (only starter projects and claims outside Skills do)")
if (SKILL / "references" / "base-resumes").exists():
    rules, bank = (SKILL / "SKILL.md").read_text(), (SKILL / "references" / "master-resume-bank.md").read_text()
    ok("Every JD tool and technology goes in the Skills lines" in rules and '"added_skill_keywords": []' in rules
       and "never in an Experience or Project bullet" in rules, "the skill's rule 12: JD tools in Skills only, recorded")
    ok(all(t in bank for t in ("PyTorch (Alex-stated 2026-12-09)", "Kubernetes, Terraform", "JD keywords in Skills lines")),
       "the bank has PyTorch, Kubernetes and Terraform, and the JD-keywords rule")
    ok("Kubernetes" in (SKILL / "references" / "base-resumes" / "cloud.tex").read_text()
       and "PyTorch" in (SKILL / "references" / "base-resumes" / "ml.tex").read_text(), "the base resumes list them")
