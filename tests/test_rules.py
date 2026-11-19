import os
JH = os.environ.get("JH_TEST_DIR", os.getcwd())
os.chdir(JH)
import sys, tomllib; sys.path.insert(0, JH); import apply as A
ans = tomllib.load(open("answers.toml", "rb"))
CASES = {
 "How did you hear about this job?": "misc.how_did_you_hear",
 "From when are you available?": "availability.earliest_start",
 "When are you available?": "availability.earliest_start",
 "Availability date": "availability.earliest_start",
 "When would you be able to begin the internship?": "availability.earliest_start",
 "Graduation month/year": "education.graduation",
 "What is your expected degree completion date?": "education.graduation",
 "Have you worked in a contingent/contractor capacity for Acme?": None,
 "How did you hear about us?": "misc.how_did_you_hear",
 "Are you legally authorized to work in the United States?": "work_authorization.legally_authorized_us",
 "Are you currently eligible to work in the U.S.?": "work_authorization.legally_authorized_us",
 "Will you now or in the future require sponsorship for employment visa status (e.g., H-1B visa status)?": "work_authorization.requires_sponsorship_future",
 "Do you require visa sponsorship?": "work_authorization.requires_sponsorship_now",
 "Will you require sponsorship in the future?": "work_authorization.requires_sponsorship_future",
 "Are you a U.S. person as defined by ITAR?": "work_authorization.us_person_export_control",
 "Are you a U.S. citizen?": "work_authorization.us_citizen",
 "Country of citizenship": "personal.citizenship_country",
 "What is your nationality?": "personal.citizenship_country",
 "Are you a permanent resident (green card holder)?": "work_authorization.permanent_resident",
 "Do you have an active security clearance?": "work_authorization.security_clearance",
 "Are you willing to obtain a security clearance?": "work_authorization.willing_to_obtain_clearance",
 "What is your current visa status?": "work_authorization.visa_status",
 "Gender": "eeo.gender", "What is your gender identity?": "eeo.gender",
 "Are you Hispanic/Latino?": "eeo.hispanic_latino", "Race": "eeo.race_ethnicity",
 "Please select your ethnicity": "eeo.race_ethnicity", "Veteran Status": "eeo.veteran",
 "Protected veteran status": "eeo.veteran", "Disability Status": "eeo.disability",
 "Do you identify as transgender?": "eeo.transgender", "Sexual orientation": "eeo.sexual_orientation",
 "Pronouns": "personal.pronouns", "First Name": "personal.first_name", "Last Name": "personal.last_name",
 "Preferred First Name": "personal.preferred_name", "Full name": "personal.full_name", "Name": "personal.full_name",
 "Email": "personal.email", "Email address": "personal.email", "Phone": "personal.phone",
 "Mobile phone number": "personal.phone", "LinkedIn Profile": "personal.linkedin", "GitHub URL": "personal.github",
 "Portfolio URL": "personal.website", "Website": "personal.website", "Address Line 1": "personal.street_address",
 "Street address": "personal.street_address", "City": "personal.city", "State": "personal.state",
 "Zip code": "personal.postal_code", "Postal code": "personal.postal_code", "Current location": "personal.location",
 "Country": "personal.country", "Are you at least 18 years of age?": "personal.over_18",
 "GPA": "education.gpa", "Expected graduation date": "education.graduation", "School": "education.school",
 "University": "education.school", "Degree": "education.degree", "Major": "education.major",
 "Field of study": "education.major", "Have you previously worked for this company?": "experience.previously_employed_here",
 "Current company": "experience.most_recent_employer", "Current title": "experience.most_recent_title",
 "When can you start?": "availability.earliest_start", "Earliest start date": "availability.earliest_start",
 "Are you willing to relocate?": "availability.willing_to_relocate", "Desired salary": "compensation.expected_salary",
 "Expected hourly rate": "compensation.expected_hourly", "Do you have any relatives working at this company?": "misc.relatives_at_company",
 "Are you subject to a non-compete agreement?": "misc.non_compete", "Do you consent to a background check?": "misc.background_check_consent",
 "Do you agree to receive text messages about your application?": "misc.sms_consent",
 "Why do you want to work at Northwind?": "why_company", "Cover letter": "cover_letter_text",
 # Wing / Duolingo
 "What is your current University grade?": "education.current_year",
 "What year are you in school?": "education.current_year",
 "If you require work authorization, what kind? (If you do not require work authorization sponsorship please select Not Applicable.)":
     "work_authorization.authorization_type",
 "Do you require work authorization?": "work_authorization.requires_work_authorization",
 "Do you require work authorization sponsorship?": "work_authorization.requires_sponsorship_now",
 "Are you a current or former Alphabet employee, intern, temporary worker, contractor, or vendor?": "experience.previously_employed_here",
 "How do you pronounce your name? (e.g., 'An-na' or 'Ah-na')": "personal.name_pronunciation",
 "What are your pronouns?": "personal.pronouns",
 "Undergraduate GPA": "education.bachelor_gpa", "GPA": "education.gpa",
 "Are you willing to work from the office location of the job?": "availability.onsite_ok",
 "Do you have a Duolingo account? If yes, what is your username?": "misc.has_company_account",
 "Which office location are you most interested in?": "preferred_office",
 "If so, are you eligible or currently in a period of Optional Practical Training (OPT)?": "work_authorization.opt_eligible",
 "After the OPT, are you eligible for a 24-month OPT extension?": "work_authorization.stem_opt_eligible",
 # Hex / an earlier employer
 "How did you hear about Hex? (eg LinkedIn, Friend, Product Hunt, etc.)": "misc.how_did_you_hear",
 "LinkedIn Profile": "personal.linkedin",
 "Do you now or in the future require sponsorship or support from an employer to maintain work authorization in the United States (e.g., F-1 OPT/CPT, H-1B, O-1, TN, Green Card sponsorship, etc.)?":
     "work_authorization.requires_employer_support",
 "Will you now or in the future require sponsorship for employment visa status (e.g. H-1B)?": "work_authorization.requires_sponsorship_future",
 "Are you currently on OPT?": None,
}
fails = 0
for q, want in CASES.items():
    rule, _, _ = A.answer_for(q, ans, {})
    got = (rule or {}).get("answer") or (rule or {}).get("special")
    if got != want:
        fails += 1; print(f"FAIL  {q!r}\n      got {got}, want {want}")
print(f"{len(CASES) - fails}/{len(CASES)} questions routed to the right answer")
