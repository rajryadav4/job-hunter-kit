import os
JH = os.environ.get("JH_TEST_DIR", os.getcwd())
os.chdir(JH)
import sys, tomllib; sys.path.insert(0, JH); import fetch_jobs as F
cfg = tomllib.load(open(JH + "/config.toml", "rb"))
J = lambda desc="", company="Acme", title="Software Engineer Intern", url="https://acme.com/j/1", spon="": \
    {**F.job("t", company, title, "Seattle, WA", url, None, desc), "sponsorship": spon}
CASES = [
 # (job, should_skip, label)
 (J("We welcome F-1 students on CPT/OPT. This internship does not offer H-1B sponsorship."), False, "CPT/OPT ok + no H-1B -> APPLY"),
 (J("Students on CPT are eligible. We do not provide visa sponsorship."), False, "CPT eligible + no sponsorship -> APPLY"),
 (J("Build backend services in Python."), False, "nothing about sponsorship -> APPLY (check)"),
 (J("We sponsor H-1B visas for interns who convert."), False, "offers sponsorship -> APPLY"),
 (J("Candidates must be authorized to work in the U.S. without sponsorship now or in the future."), True, "without sponsorship, no CPT -> SKIP"),
 (J("We are unable to sponsor visas for this role."), True, "unable to sponsor -> SKIP"),
 (J("Sponsorship is not available for this position."), True, "sponsorship not available -> SKIP"),
 (J("We do not accept candidates on CPT or OPT."), True, "refuses CPT/OPT -> SKIP"),
 (J("F-1 students are not eligible for this internship."), True, "F-1 not eligible -> SKIP"),
 (J(spon="Does Not Offer Sponsorship"), True, "Simplify 'Does Not Offer Sponsorship', no CPT info -> SKIP"),
 (J("Interns on CPT welcome.", spon="Does Not Offer Sponsorship"), False, "Simplify no-sponsor but JD says CPT welcome -> APPLY"),
 (J(spon="Offers Sponsorship"), False, "Simplify 'Offers Sponsorship' -> APPLY"),
 (J(spon="U.S. Citizenship is Required"), True, "Simplify citizenship -> SKIP"),
 (J("Applicants must be U.S. citizens."), True, "must be U.S. citizens (plural) -> SKIP"),
 (J("Must be a U.S. citizen to be considered."), True, "must be a U.S. citizen -> SKIP"),
 (J("This position requires U.S. citizenship."), True, "requires U.S. citizenship -> SKIP"),
 (J("Access to export-controlled information; must be a U.S. person as defined by ITAR."), True, "ITAR / US person -> SKIP"),
 (J("Ability to obtain and maintain a Secret security clearance."), True, "clearance -> SKIP"),
 (J("Must pass a polygraph."), True, "polygraph -> SKIP"),
 (J("U.S. Citizenship or Permanent Work Authorization is required due to federal contract requirements."), True, "citizenship or permanent work authorization required -> SKIP"),
 (J("Public Trust investigation required."), True, "public trust -> SKIP"),
 (J("We are an equal opportunity employer and do not discriminate based on citizenship status."), False, "EEO 'citizenship status' wording -> APPLY"),
 (J("Offer contingent on a standard background check."), False, "normal background check -> APPLY"),
 (J("Opt in to our newsletter. We do not sponsor visas."), True, "'opt in' is not OPT -> SKIP"),
 (J(company="Lockheed Martin"), True, "defense contractor -> SKIP"),
 (J(company="NASA Jet Propulsion Lab"), True, "NASA -> SKIP"),
 (J(company="Department of Energy"), True, "government agency -> SKIP"),
 (J(company="LLNL"), True, "a national lab by its short name (LLNL) -> SKIP"),
 (J(company="Metropolitan Transportation Authority"), True, "a public transit authority -> SKIP"),
 (J(company="Inline Systems"), False, "a company whose name merely contains inl -> OK"),
 (J(url="https://www.amazon.jobs/en/jobs/10587087/sde-co-op"), True, "amazon.jobs (sign in with an Amazon account) -> SKIP"),
 (J(url="https://www.usajobs.gov/job/123"), True, ".gov site -> SKIP"),
 (J(company="Stripe", title="Public Sector Software Engineer Intern"), True, "public sector role -> SKIP"),
 (J(company="Stripe"), False, "normal company -> APPLY"),
]
# degree level (eligibility.degree_level = "masters"): postings only for undergraduates or only for PhD students
ms = {**cfg, "eligibility": {**cfg.get("eligibility", {}), "degree_level": "masters"}}
DEGREE = [
 (J("Candidates must be enrolled in an undergraduate degree program.", title="Software Engineer Intern, Undergraduate - Summer 2027"), True, "MS: 'Undergraduate' title -> SKIP"),
 (J("Candidates must be enrolled in an undergraduate degree program and graduate in 2027."), True, "MS: must be enrolled in undergraduate -> SKIP"),
 (J("Currently pursuing or recently completed a BS or MS in Computer Science."), False, "MS: BS or MS -> APPLY"),
 (J("You must be currently enrolled in a Bachelor's or Master's program."), False, "MS: Bachelor's or Master's -> APPLY"),
 (J("Requirements: Bachelor's degree in Computer Science."), False, "MS: a Bachelor's degree (which you have) -> APPLY"),
 (J(title="Undergraduate/Graduate Software Engineering Intern"), False, "MS: Undergraduate/Graduate title -> APPLY"),
 (J("This internship is open only to undergraduates."), True, "MS: open only to undergraduates -> SKIP"),
 (J("We're looking for rising juniors and seniors."), True, "MS: rising juniors -> SKIP"),
 (J("Must be pursuing a PhD in machine learning."), True, "MS: must be pursuing a PhD -> SKIP"),
 (J("Must be pursuing a PhD or MS in machine learning."), False, "MS: PhD or MS -> APPLY"),
 (J("PhD students only."), True, "MS: PhD students only -> SKIP"),
]
bad = 0
ALL = [(j, want, label, cfg) for j, want, label in CASES] + [(j, want, label, ms) for j, want, label in DEGREE]
ALL.append((J("Candidates must be enrolled in an undergraduate degree program."), False, "degree check off by default -> APPLY", cfg))
av = {**ms, "search": {**cfg.get("search", {}), "available_from": "2027-05-27"}}
for desc, want, label in [
        ("Starting Date: January 2027. Python.", True, "start date January 2027 -> SKIP"),
        ("This is a temporary/seasonal position running from January 2027 through June 2027.", True, "running from January 2027 -> SKIP"),
        ("Winter / Spring Co-Op: January 11, 2027 - April 30, 2027", True, "Winter / Spring co-op from January 11, 2027 -> SKIP"),
        ("Start Date: Fall 2026/Spring 2027/Summer 2027 (flexible)", False, "flexible start incl. Summer 2027 -> APPLY"),
        ("Founded in 2015. Graduating in December 2027 or later. Start dates in May or June.", False, "other dates aren't start dates -> APPLY"),
        ("Start date: May 2027 to August 2027", False, "starts May 2027 -> APPLY"),
        ("What's Required: Bachelor’s degree expected between Fall 2027 and Spring 2028.", True, "MS: Bachelor's degree expected -> SKIP"),
        ("Bachelor’s or Master’s degree expected in 2028.", False, "MS: Bachelor's or Master's expected -> APPLY"),
        ("This internship is designed for current undergraduate students (juniors and seniors).", True, "MS: current undergraduate students -> SKIP"),
        ("Open to current undergraduate or graduate students.", False, "MS: undergraduate or graduate students -> APPLY")]:
    ALL.append((J(desc), want, label, av))
ALL.append((J(title="DoW Forward Deployed Engineer Intern (N/A)"), True, "Department of War (DoW) role -> SKIP", cfg))
HW_BAD = False
grad = {**av, "eligibility": {**av["eligibility"], "graduation": "2028-05"}}
for desc, want, label in [
        ("Pursuing an undergraduate or Masters degree with expected graduation in Spring/Summer 2027.", True, "grad May 2028: Spring/Summer 2027 only -> SKIP"),
        ("with expected graduation in Fall 2027 or Spring/Summer 2028.", False, "grad May 2028: Fall 2027 or Spring/Summer 2028 -> APPLY"),
        ("graduating between December 2027 and August 2028.", False, "grad May 2028: between Dec 2027 and Aug 2028 -> APPLY"),
        ("graduating between December 2026 and June 2027.", True, "grad May 2028: between Dec 2026 and Jun 2027 -> SKIP"),
        ("an expected graduation date of December 2027 or later.", False, "grad May 2028: Dec 2027 or later -> APPLY"),
        ("with plans to graduate in December 2027 or sometime in 2028.", False, "grad May 2028: Dec 2027 or sometime in 2028 -> APPLY"),
        ("Requirements: Currently pursuing a Bachelor's in Electrical, Computer, or Robotics Engineering.", True, "MS: currently pursuing a Bachelor's -> SKIP"),
        ("Currently pursuing a Bachelor's, Master's, or PhD degree in cybersecurity.", False, "MS: Bachelor's, Master's, or PhD -> APPLY"),
        ("Required Qualifications - Currently pursuing a B.S. or M.S. in Computer Science, AI, Data Science.", False, "MS: a B.S. or M.S. -> APPLY"),
        ("Currently pursuing a B.S. in Computer Science. Strong Python skills.", True, "MS: a B.S. only -> SKIP"),
        ("We are restoring America's ability to produce nuclear fuel through uranium enrichment.", True, "nuclear fuel (export-controlled) -> SKIP")]:
    ALL.append((J(desc), want, label, grad))
for t, hw in [("AMS Design Verification Engineer Intern", True), ("Optics Engineering Intern", True), ("Electrical Engineer, 2027 Internship", True),
              ("Hardware Security Engineer Intern", False), ("Embedded Software Engineer Intern", False), ("QPU Build Co-Op – Optics & Data Analysis", False)]:
    if F.hardware_only(t) != hw:
        print(f"BAD  hardware_only({t!r}) should be {hw}")
        HW_BAD = True
ALL.append(({**J(), "location": "McChord AFB, WA"}, True, "on an Air Force base -> SKIP", cfg))
ALL.append(({**J(), "location": "Dow, IL"}, False, "a town called Dow -> APPLY", cfg))
ALL.append((J(url="https://lifeattiktok.com/search/7694365861943953717"), True, "TikTok careers (sign in to apply) -> SKIP", cfg))
for j, want, label, c in ALL:
    why = F.screen(j, c); got = bool(why)
    if got != want: bad += 1
    print(f"{'ok ' if got == want else 'BAD'} {'SKIP' if got else 'APPLY':5} {label}" + (f"   [{why}]" if got else ""))
print(f"\n{len(ALL) - bad}/{len(ALL)} eligibility cases correct")
if HW_BAD:
    sys.exit(1)  # a hardware title judged wrong fails the suite
