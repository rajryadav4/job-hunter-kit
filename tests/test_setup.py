"""The setup questionnaire (setup_profile.py, /setup): it writes answers.toml and config.toml from the form, keeps every
comment and rule, changes only what you changed, and Job Hunter's form engine reads the result."""
import os
JH = os.environ.get("JH_TEST_DIR", os.getcwd())
os.chdir(JH)
import io, json, sys, tomllib, zipfile
from pathlib import Path
os.environ["HOME"] = str(Path(JH) / "home")  # the resume skill lives in a fake home, never yours
sys.path.insert(0, JH)
import tomledit as T
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)

# ---- the TOML editor
src = '''# top comment
[search]
# keywords comment
keywords = ["a", "b",
            "c"]   # trailing
max_age_days = 14  # days
[[rule]]
match = "x"
[list]
min_fit = 7
'''
out = T.set_many(src, {"search.keywords": ["z"], "search.max_age_days": 5, "list.size": 100, "new.key": 'v "q"'})
d = tomllib.loads(out)
ok(d["search"]["keywords"] == ["z"] and d["search"]["max_age_days"] == 5 and d["list"]["size"] == 100 and d["new"]["key"] == 'v "q"',
   "values set, a multi-line list replaced, new keys and tables added")
ok("# keywords comment" in out and "# days" in out and "# top comment" in out and d["rule"] == [{"match": "x"}],
   "comments and [[rule]] arrays kept")
ok("[address.a]" not in T.remove_sections("[p]\nx = 1\n# see [address.*] below\n[address.a]\ncity = 'x'\n[q]\ny = 2\n", "address.")
   and "see [address.*] below" in T.remove_sections("[p]\nx = 1\n# see [address.*] below\n[address.a]\ncity = 'x'\n", "address."),
   "remove_sections drops whole tables, never text inside a comment")

# ---- a new install: no answers.toml yet
import setup_profile as SP
Path("answers.toml").unlink()
v = SP.current()
ok(v["first_name"] == "" and v["job_types"] == ["Internship", "Co-op"] and v["mode"] in ("dry-run", "submit"),
   "a new install starts from the defaults")
ok("First name (legal)" in SP.missing(v) and "Your status in the U.S." in SP.missing(v), "required fields are listed as missing")
ids = [f["id"] for f in SP.FIELDS]
ok(len(ids) == len(set(ids)) and all(f["step"] in {s[0] for s in SP.STEPS} for f in SP.FIELDS)
   and all(f["kind"] in ("text", "textarea", "email", "url", "number", "date", "month", "yesno", "choice", "multi", "list", "file")
           for f in SP.FIELDS), "every field has a unique id, a step and a known kind")
ok(sum(f["kind"] == "yesno" for f in SP.FIELDS) >= 15 and sum(f["kind"] == "multi" for f in SP.FIELDS) >= 3,
   "yes/no buttons and tick boxes for the simple questions")

v.update(first_name="Alex", last_name="Rivera", email="alex@example.com", phone="+1 (555) 555-0199", street="1 Main St",
         city="Austin", state="Texas", state_code="TX", zip="78701", school="Example University", degree="Master of Science",
         major="Computer Science", graduation="2028-05", start="2026-09", status="F-1 student (CPT / OPT)", sponsor_now="No",
         sponsor_future="Yes", cpt="Yes", opt="Yes", stem_opt="Yes", available_from="2027-05-20", roles=["Software Engineering", "Data Science"],
         more_keywords=["fintech"], min_score=80, per_day=15, ask_first="Yes", always_include="Both jobs", gender="Male")
r = SP.save(v)
ok(r["ok"] and r["missing"] == [], f"saved, nothing required missing ({r['missing']})")
a = tomllib.loads(Path("answers.toml").read_text())
ex = tomllib.loads(Path("answers.example.toml").read_text())
ok(a["personal"]["full_name"] == "Alex Rivera" and a["personal"]["phone_digits"] == "5555550199" and a["personal"]["preferred_name"] == "Alex",
   "contact details, with the derived ones (full name, phone digits, preferred name)")
ok(list(a["address"]) == ["home"] and a["address"]["home"]["city"] == "Austin" and a["address"]["home"]["default"] is True,
   "one home address instead of the example's sample ones")
ok(a["education"]["graduation"] == "May 2028" and a["education"]["graduation_month"] == "May" and a["education"]["degree_short"] == "MS"
   and a["education"]["start_month_year"] == "September 2026", "education, with month and year spelled out")
w = a["work_authorization"]
ok(w["on_f1"] == "Yes" and w["uses_cpt"] == "Yes" and w["requires_sponsorship_future"] == "Yes" and w["us_citizen"] == "No"
   and w["us_person_export_control"] == "No" and "CPT" in w["visa_status"] and w["authorization_type"] == "CPT",
   "F-1 on CPT: every work-authorization answer follows from it")
ok(len(a["rule"]) == len(ex["rule"]) and a["eeo"]["gender"] == "Male" and a["eeo"]["race_ethnicity"] == SP.DECLINE,
   "every question rule kept; EEO answers default to Decline")
c = tomllib.loads(Path("config.toml").read_text())
ok(c["eligibility"]["degree_level"] == "masters" and c["eligibility"]["graduation"] == "2028-05" and c["search"]["available_from"] == "2027-05-20",
   "config: degree level, graduation and start date for the eligibility checks")
ok(c["eligibility"]["skip_citizenship_required"] is True and c["eligibility"]["skip_security_screening"] is True,
   "not a citizen: citizenship-only and clearance jobs are skipped")
ok("software engineer" in c["search"]["keywords"] and "fintech" in c["search"]["keywords"] and "intern" in c["search"]["title_must_include"]
   and "data scientist" in c["selection"]["preferred_roles"], "config: search words and target roles from the ticked roles")
ok(c["list"]["min_fit"] == 8 and c["auto_apply"]["max_submits_per_day"] == 15 and c["approval"]["mode"] == "batch",
   "config: lowest score 80/100 -> 8/10, the daily limit, ask before sending")
rules = json.loads(Path("data/resume_rules.json").read_text())
ok(rules["always_include"] == "Both jobs" and rules["pages"] == "Jake's up to 2 pages", "resume rules saved for building the bank")

# the form engine reads the result
import apply, me
key, addr = apply.address_for({"location_city_used": "Boston, MA"}, {}, a)
ok(key == "home" and addr["full_address"] == "1 Main St, Austin, TX 78701", "the form engine uses the home address")
_, ans, _ = apply.answer_for("Will you now or in the future require sponsorship?", a, {})
ok(ans == "Yes", "...and answers the sponsorship question from it")
ok(me.name() == "Alex Rivera" and "an MS Computer Science student at Example University" in me.about()
   and "CPT" in me.work_authorization(), f"prompts name the applicant ({me.about()[:70]})")
legacy = {"address": {k: {"street_address": "s", "city": k, "state": "S", "state_code": "ST", "postal_code": "1"}
                      for k in ("seattle", "san_jose", "boston")}}
ok(apply.address_for({"location_city_used": "Boston, MA"}, {}, legacy)[0] == "boston"
   and apply.address_for({"location_city_used": "Austin, TX"}, {}, legacy)[0] == "seattle", "older three-city answers still work")

# ---- coming back: the page shows what's saved, and saving changes only what you changed
v2 = SP.current()
ok(v2["first_name"] == "Alex" and v2["status"] == "F-1 student (CPT / OPT)" and v2["graduation"] == "2028-05"
   and set(v2["roles"]) == {"Software Engineering", "Data Science"} and v2["more_keywords"] == ["fintech"] and v2["min_score"] == 80,
   "the questionnaire shows the saved answers next time")
cfg = Path("config.toml").read_text()  # keywords tuned by hand in config.toml, then the page opened again
Path("config.toml").write_text(T.set_value(cfg, "search", "keywords", ["intern", "hand", "tuned"]))
v2 = SP.current()
v2["phone"] = "+1 (555) 555-0123"
r = SP.save(v2)
c = tomllib.loads(Path("config.toml").read_text())
a = tomllib.loads(Path("answers.toml").read_text())
ok(a["personal"]["phone"] == "+1 (555) 555-0123" and c["search"]["keywords"] == ["intern", "hand", "tuned"] and r["backup"],
   "only the changed phone is written; keywords tuned elsewhere stay; the old answers.toml is backed up")

# U.S. citizen
v3 = SP.current(); v3.update(status="U.S. citizen", skip_citizen="No")
SP.save(v3)
a = tomllib.loads(Path("answers.toml").read_text()); c = tomllib.loads(Path("config.toml").read_text())
ok(a["work_authorization"]["us_citizen"] == "Yes" and a["work_authorization"]["requires_sponsorship_now"] == "No"
   and c["eligibility"]["skip_citizenship_required"] is False and c["eligibility"]["skip_no_sponsorship"] is False
   and c["eligibility"]["skip_security_screening"] is False, "a U.S. citizen: no citizenship or sponsorship skips")

# ---- the resume, into the skill
sk = SP.skill_dir()
ok(str(sk).startswith(JH), "the skill folder is under the test's home")
text = "Alex Rivera\nSoftware Engineer Intern, Acme (June 2025 - Aug 2025)\n" + "Built a Python service that cut report time by 40%. " * 8
p = SP.store_resume("My Resume.txt", text.encode())
ok(Path(p).exists() and "cut report time" in Path(p).read_text(), "a text resume is stored in references/original-resumes/")
buf = io.BytesIO()
with zipfile.ZipFile(buf, "w") as z:
    z.writestr("word/document.xml", "<w:document><w:body>" + "".join(f"<w:p><w:r><w:t>{l}</w:t></w:r></w:p>" for l in text.splitlines()) + "</w:body></w:document>")
p = SP.store_resume("resume.docx", buf.getvalue())
ok("Acme" in Path(p).read_text() and Path(p).name == "resume.txt", "a Word resume is read too")
try:
    SP.store_resume("tiny.txt", b"hello")
    ok(False, "a file with almost no text is refused")
except ValueError:
    ok(True, "a file with almost no text is refused")
try:
    SP.store_resume("x.exe", b"MZ" * 300)
    ok(False, "other file types are refused")
except ValueError:
    ok(True, "other file types are refused")
ok(not SP.build_bank()[0], "building the bank needs the skill installed (and Claude)")
st = SP.status()
ok(st["answers"] and st["resume"] and not st["bank"], "status: answers saved, resume added, bank not built yet")
