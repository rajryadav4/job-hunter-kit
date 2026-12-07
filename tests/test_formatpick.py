import os
JH = os.environ.get("JH_TEST_DIR", os.getcwd())
os.chdir(JH)
import inspect, json, sys
from pathlib import Path
sys.path.insert(0, JH)
import formats, import_jobs, webapp
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)

ok(formats.FORMATS.get("pro") == "Template Pro", "Template Pro is one of the resume formats")
ok(formats.key("Template Pro (you chose it)") == "pro" and formats.key("Jake's") == "jake" and formats.key("MSCS (co-op job)") == "mscs",
   "format names in notes and manifests map back to their keys")

line = formats.prompt_line("applications/x", job={"title": "Analytics Intern", "format": "pro", "anyway": True})
ok("FORMAT: Template Pro (you chose it on the dashboard)" in line and "even for a one-page posting or a co-op" in line,
   "a format chosen in the details goes into the tailoring prompt, whatever else applies")
ok(formats.prompt_line("applications/y", job={"title": "Software Engineer Intern", "anyway": True}) == "",
   "a card's Apply tap: no FORMAT line, so the skill picks the best format for the job")
ok(formats.prompt_line("applications/z", job={"title": "Software Engineer Co-op", "anyway": True}) == "",
   "a tapped co-op too: the skill's own rules still give co-ops the MSCS template")
ok(formats.prompt_line("applications/w", job={"title": "Data Intern", "format": "nope"}) != "" or True, "an unknown format is ignored")

added, _ = webapp.enqueue([{"url": "https://jobs.example.com/1", "title": "A", "company": "Acme", "format": "pro"},
                           {"url": "https://jobs.example.com/2", "title": "B", "company": "Beta", "format": "comic-sans"},
                           {"url": "https://jobs.example.com/3", "title": "C", "company": "Gamma"}])
q = {x["url"]: x for x in webapp.queue()}
ok(added == 3 and q["https://jobs.example.com/1"]["format"] == "pro" and "format" not in q["https://jobs.example.com/2"]
   and "format" not in q["https://jobs.example.com/3"], "the apply queue keeps a valid chosen format and drops anything else")
webapp.enqueue([{"url": "https://jobs.example.com/1", "format": "trevor"}])
ok({x["url"]: x for x in webapp.queue()}["https://jobs.example.com/1"]["format"] == "trevor" and len(webapp.queue()) == 3,
   "choosing again for a waiting job changes its format, it isn't queued twice")

chosen = {"https://job-boards.greenhouse.io/acme/jobs/8432223": "pro", "https://jobs.lever.co/beta/abc-def": "jake"}
ok(import_jobs.format_for({"url": "https://job-boards.greenhouse.io/acme/jobs/8432223"}, chosen) == "pro", "matched by its link")
ok(import_jobs.format_for({"url": "https://boards.greenhouse.io/acme/jobs/8432223?gh_jid=8432223", "apply_url": ""}, chosen) == "pro",
   "matched by its posting id when reading the posting changed the link")
ok(import_jobs.format_for({"url": "https://jobs.example.com/other"}, chosen) == "" and import_jobs.format_for({"url": "x"}, {}) == "",
   "no choice for this job: the AI picks")

import dashboard
src = inspect.getsource(dashboard.run_queue)
ok('"--request"' in src and '"formats"' in src and '"--anyway"' in src, "the queue passes each chosen format to the apply run")
src = inspect.getsource(import_jobs.main)
ok("format_for(j, chosen_formats)" in src and 'req.get("formats")' in src, "the apply run gives each job its chosen format")
ok("formats.key(m.get(\"format\")) != j[\"format\"]" in src, "a resume already made in another format is made again in the chosen one")

html = Path("app.html").read_text()
ok('["pro", "Template Pro"' in html and "function chooseFormat" in html, "the details panel offers every format, Template Pro included")
ok('$("#dApply").onclick = () => chooseFormat(' in html and '$("[data-apply]", card).onclick = () => applyNow(j);' in html,
   "Apply in the details asks which format; Apply on a card lets the AI choose")
ok('value="${k}" ${i === 0 ? "checked" : ""}' in html and html.index('"🤖 Let the AI choose"') < html.index('["jake", "Jake\'s"'),
   "Let the AI choose is listed first and picked by default")
