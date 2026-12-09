#!/usr/bin/env python3
"""
Open each tailored application in a real browser and fill it from answers.toml:
contact details, education, work authorization, EEO questions, availability, the
tailored resume + cover letter uploads and "why this company" boxes. Then it hands
control to you to check everything, answer what's left, and click Submit.

Run it yourself (not from cron):  python apply.py
"""
import csv
import json
import os
import re
import tomllib
from datetime import datetime
from pathlib import Path

from playwright.sync_api import sync_playwright

import ledger
import memory
import status

ROOT = Path(__file__).resolve().parent
APPS = ROOT / "applications"
try:
    MIN_FIT = int(tomllib.loads((ROOT / "config.toml").read_text()).get("search", {}).get("min_fit_to_apply", 0))
except Exception:
    MIN_FIT = 0
# These sources link to a job-board listing; the real form is behind its "Apply" button.
from fetch_jobs import JOB_BOARDS  # noqa: E402  (their own page links to the real form)
DECLINE = ("decline", "prefer not", "don't wish", "do not wish", "not to answer",
           "choose not", "not to disclose", "not to self", "wish to answer")

# Tags every form field with data-jh and returns its question text, own label and options.
SCAN_JS = r"""
() => {
  // (Workable's icons carry the fallback text "SVGs not supported by this browser.")
  const txt = e => (e && (e.innerText || e.textContent) || '').replace(/SVGs not supported by this browser\.?/gi, '').replace(/\s+/g, ' ').trim();
  // (SmartRecruiters) fields can sit inside web components' open shadow roots: look in those too, in page order
  const deepAll = (sel, root = document, out = []) => { for (const e of root.querySelectorAll('*')) {
      if (e.matches(sel)) out.push(e); if (e.shadowRoot) deepAll(sel, e.shadowRoot, out); } return out; };
  const shadowy = [...document.querySelectorAll('*')].some(e => e.shadowRoot);
  const all = sel => shadowy ? deepAll(sel) : [...document.querySelectorAll(sel)];
  const rootOf = e => e.getRootNode ? e.getRootNode() : document;  // the document, or the shadow root it's in
  const hostOf = e => { const r = rootOf(e); return r && r.host ? r.host : null; };  // the component around it
  const PLACEHOLDER = /^(select|choose|search|pick|type)\b[^a-z]*(one|an option|here)?[.…\s]*$/i;
  const FIELDS_SEL = 'input:not([type=hidden]), select, textarea, [role=combobox], [aria-haspopup=listbox]';
  const seen = e => { const r = e.getBoundingClientRect();
    return !!(r.width || r.height) && (!e.checkVisibility || e.checkVisibility({checkOpacity: true, checkVisibilityCSS: true})); };
  const shownCount = a => [...a.querySelectorAll(FIELDS_SEL)].filter(seen).length;
  const labelFor = el => {
    let t = '';
    const lb = el.getAttribute('aria-labelledby');  // wins over aria-label (Rippling's aria-label is "Select...")
    if (lb) t = txt(rootOf(el).getElementById(lb.split(/\s+/)[0]));  // the label, not the description after it
    if (!t && el.id) { const l = rootOf(el).querySelector(`label[for="${CSS.escape(el.id)}"]`); if (l) t = txt(l); }
    if (!t) t = el.getAttribute('aria-label') || '';
    if (!t) { const l = el.closest('label'); if (l) t = txt(l); }
    // (Duolingo) the <label for> names the group around a dropdown's button, not the button itself
    for (let a = el.parentElement, d = 0; !t && a && d < 6 && !a.matches('form, fieldset'); d++, a = a.parentElement) {
      if (shownCount(a) > 1) break;  // past this field's own block
      if (a.id) { const l = rootOf(a).querySelector(`label[for="${CSS.escape(a.id)}"]`); if (l && !l.contains(el)) t = txt(l); }
      // (Duolingo) or the hidden input in the block that holds the picked value ("School": a search-and-pick box)
      if (!t) { const l = [...a.querySelectorAll('label[for]')].find(x => { const v = rootOf(x).getElementById(x.htmlFor);
        return v && v.type === 'hidden' && a.contains(v); }); if (l) t = txt(l); }
    }
    if (!t && hostOf(el)) t = hostOf(el).getAttribute('label') || hostOf(el).getAttribute('aria-label') || '';  // the component's own label
    return PLACEHOLDER.test(t) ? '' : t;
  };
  // a parent of the field (the same block) says it's required: aria-required="true" on the group around a dropdown
  const groupRequired = el => { for (let a = el.parentElement, d = 0; a && d < 6 && !a.matches('form, fieldset'); d++, a = a.parentElement) {
      if (shownCount(a) > 1) return false;
      if (a.getAttribute('aria-required') === 'true' || a.querySelector('input[type=hidden][required]')) return true;
    } return false; };
  // a label that names one choice ("Yes", "Python"), not the question
  const isOption = l => { if (l.tagName !== 'LABEL') return false;
    const t = l.htmlFor ? rootOf(l).getElementById(l.htmlFor) : l.querySelector('input');
    return !!t && /^(radio|checkbox)$/i.test(t.type || ''); };
  const question = el => {
    const fs = el.closest('fieldset');
    if (fs) {  // <legend>, or (Ashby) the fieldset's own <label> above its choices
      const q = [...fs.querySelectorAll('legend, label')].find(x => x.closest('fieldset') === fs && !isOption(x) && txt(x));
      if (q) return txt(q);
    }
    const grp = el.closest('[role=radiogroup],[role=group]');
    if (grp) { const t = grp.getAttribute('aria-label') || (grp.getAttribute('aria-labelledby') ? txt(rootOf(grp).getElementById(grp.getAttribute('aria-labelledby'))) : ''); if (t) return t; }
    const choice = /^(radio|checkbox)$/i.test(el.type || '');
    let c = el.parentElement;
    for (let d = 0; c && d < 6; d++, c = c.parentElement) {
      // a choice's question sits in its own block: past text boxes and dropdowns it's another field's label
      if (choice && c.querySelector('input:not([type=radio]):not([type=checkbox]):not([type=hidden]), select, textarea')) return '';
      // the nearest heading or label BEFORE the field (Breezy puts an unlinked <h3> above each box), never one that
      // labels another field
      let best = null;
      for (const cand of c.querySelectorAll('legend, label, h3, h4, .application-label, [class*="label"], [class*="question"]')) {
        if (isOption(cand) || cand.querySelector('input,select,textarea') || !txt(cand) || cand.contains(el)) continue;
        if (cand.tagName === 'LABEL' && cand.htmlFor && cand.htmlFor !== el.id && rootOf(cand).getElementById(cand.htmlFor)) continue;
        if (cand.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING) best = cand;
      }
      if (best) return txt(best);
    }
    return '';
  };
  // What a field shows: a <select>'s chosen option, or the value picked in a search-and-pick dropdown.
  const shownOf = el => {
    if (el.tagName === 'SELECT') { const o = el.selectedOptions[0]; return o && o.value !== '' ? txt(o) : ''; }
    if (el.getAttribute('role') !== 'combobox' && !el.getAttribute('aria-autocomplete')) return '';
    const box = el.closest('[class*="select__control"], [class*="-control"]');
    const v = box && box.querySelector('[class*="single-value"], [class*="singleValue"], [class*="multi-value"]');
    return v ? txt(v) : '';
  };
  // react-select's invisible "required" stand-in (Greenhouse): there only while its dropdown is still empty
  const isProxy = el => el.tagName === 'INPUT' && el.getAttribute('aria-hidden') === 'true' && el.tabIndex === -1
    && !/^(radio|checkbox|file)$/i.test(el.type || '');
  const proxyOf = el => { let c = el.parentElement;
    for (let d = 0; c && d < 5; d++, c = c.parentElement) {
      const px = c.querySelector('input[aria-hidden="true"][tabindex="-1"][required]');
      if (px) return px;
      if (c.querySelectorAll('[role=combobox]').length > 1) return null;
    }
    return null; };
  // Tags stay put: a field tagged by an earlier scan keeps its data-jh, only new ones get the next number. (Renumbering
  // on every scan let a scan made while a dropdown list was open shift every tag after it.)
  const out = [];
  let i = 1 + Math.max(-1, ...all('[data-jh]').map(e => parseInt(e.getAttribute('data-jh').slice(2), 10) || 0));
  const used = new Set();
  const tag = el => { let id = el.getAttribute('data-jh');
    if (!id || used.has(id)) { id = 'jh' + (i++); el.setAttribute('data-jh', id); }  // a copied node gets its own
    used.add(id); return id; };
  // a honeypot: a box people never see, there to catch bots ("hp_7f2b", "Please leave this field blank")
  const isTrap = el => { const r = el.getBoundingClientRect(), st = getComputedStyle(el);
    const tag = `${el.name || ''} ${el.id || ''} ${el.getAttribute('autocomplete') || ''}`;
    return !/^(radio|checkbox|file|hidden)$/i.test(el.type || '') && (/(^|[_-])(hp|honeypot|bot[_-]?field)([_-]|$)|honeypot/i.test(tag)
      || /leave (this )?(field )?(blank|empty)|do not (fill|complete)|don'?t fill/i.test(`${labelFor(el)} ${el.placeholder || ''}`)
      // off the page (a honeypot parked at -9999px), not just scrolled out of view: a field above the screen is real
      || st.opacity === '0' || r.right + scrollX < 0 || r.bottom + scrollY < 0 || r.left + scrollX < -500); };
  // a search box that picks from its own list (Duolingo's School / Degree): a dropdown, not the site's search bar
  const searchPick = el => { for (let a = el.parentElement, d = 0; a && d < 4; d++, a = a.parentElement) {
      if (a.querySelector('[role=listbox]')) return true; if (shownCount(a) > 1) return false; } return false; };
  for (const el of all('input, select, textarea')) {
    if (isProxy(el) || isTrap(el)) continue;
    const type = (el.getAttribute('type') || el.tagName).toLowerCase();
    const pickBox = type === 'search' && searchPick(el);
    if (['hidden', 'submit', 'button', 'image', 'reset', 'search'].includes(type) && !pickBox) continue;
    if (pickBox && !seen(el)) continue;  // its invisible twin
    const r = el.getBoundingClientRect();
    if (!(r.width || r.height) && !['file', 'radio', 'checkbox'].includes(type)) continue;
    const id = tag(el);
    let own = labelFor(el);
    if (type === 'file' && /^(attach|upload|browse|choose|select)\b/i.test(own || ''))  // "Choose a file or drop it here"
      own = question(el) || (hostOf(el) && (hostOf(el).getAttribute('label') || hostOf(el).getAttribute('data-test') || '').replace(/[_-]+/g, ' '))
        || (el.id || el.name || '').replace(/[_-]+/g, ' ');
    const isChoice = type === 'radio' || type === 'checkbox';
    out.push({
      id, type, name: el.name || '', role: el.getAttribute('role') || (pickBox ? 'combobox' : ''),
      label: isChoice ? (question(el) || (type === 'checkbox' && own) || el.name) : (own || question(el) || el.placeholder || el.name),
      option: isChoice ? own : '',
      value: el.value || '', checked: !!el.checked, placeholder: el.placeholder || '',
      required: !!(el.required || el.getAttribute('aria-required') === 'true' || groupRequired(el) || /[*✱]\s*$/.test(own || question(el))
                   || (hostOf(el) && hostOf(el).hasAttribute('required'))
                   || (el.getAttribute('role') === 'combobox' && proxyOf(el))),
      options: el.tagName === 'SELECT' ? [...el.options].map(o => o.text.trim()) : [],
      shown: shownOf(el),
      accept: el.getAttribute('accept') || '',
      hint: el.getAttribute('data-ui') || el.getAttribute('data-qa') || (hostOf(el) && hostOf(el).getAttribute('data-test')) || '',
    });
  }
  // Custom dropdowns that aren't inputs (Rippling, Workday-style): <div role=combobox>, <button aria-haspopup=listbox>
  for (const el of all('[role=combobox]:not(input):not(select), [aria-haspopup=listbox]:not(input):not(select)')) {
    if (el.querySelector('input, select')) continue;  // a search box inside: handled as that input
    const r = el.getBoundingClientRect();
    if (!(r.width || r.height)) continue;
    const id = tag(el);
    const shown = txt(el);
    out.push({id, type: 'listbox', name: el.getAttribute('name') || '', role: 'listbox', label: labelFor(el) || question(el),
              option: '', value: PLACEHOLDER.test(shown) ? '' : shown, checked: false, placeholder: '', options: [], shown: '',
              required: el.getAttribute('aria-required') === 'true' || groupRequired(el) || /[*✱]\s*$/.test(labelFor(el) || question(el)),
              accept: '', hint: ''});
  }
  // Button-style choices (Ashby Yes/No, pill selectors): short buttons sharing a question
  const SKIP = /^(upload|attach|remove|delete|submit|apply|next|back|cancel|enter manually|locate me|add|browse|dropbox|google drive|onedrive)/i;
  for (const el of all('button:not([type=submit]), [role=radio]')) {
    if (el.closest('form') === null && !el.closest('[class*="field"],[class*="question"]')) continue;
    const t = txt(el); const r = el.getBoundingClientRect();
    if (!t || t.length > 40 || SKIP.test(t) || !(r.width || r.height)) continue;
    const id = tag(el);
    out.push({id, type: 'button', name: '', role: el.getAttribute('role') || 'button', label: question(el),
              option: t, value: '', checked: el.getAttribute('aria-checked') === 'true' || el.getAttribute('aria-pressed') === 'true',
              required: /[*✱]\s*$/.test(question(el)), options: []});
  }
  return out;
}
"""


def norm(s):
    return re.sub(r"\s+", " ", (s or "").lower()).strip()


def resolve(answers, rule, job_ctx):
    """Returns (answer, fallback). Fallback is used only when a field can't be skipped."""
    if "text" in rule:
        return rule["text"], ""
    if "special" in rule:
        return job_ctx.get(rule["special"]) or "", job_ctx.get(rule["special"] + "_fallback") or ""
    sect, key = rule["answer"].split(".", 1)
    table = answers.get(sect, {})
    return str(table.get(key, "")), str(table.get(key + "_fallback", ""))


SECTION_RE = {"employment": re.compile(r"^(company( name)?|employer( name)?|current (company|employer))\b"),
              "education": re.compile(r"^(school|university|college|degree|discipline|field of study|major)\b")}
DATE_PART_RE = re.compile(r"^(start|end)(ing)? date[ ,(-]*(month|year)\b")
# A whole date inside an Employment / Education block ("Start date", "From", "End date")
FULL_DATE_RE = re.compile(r"^(?:(start|end)(?:ing)? date|date (start|end)ed|(from|to))(?: date)?$")
MONTHS = "january february march april may june july august september october november december".split()


def section_answer(label, section, answers, recent=True):
    """Answers that depend on which block a field is in. Returns None when this isn't such a field, "" when it is
    but your answers don't say (left for you), else the answer. Employment uses your most recent job
    ([experience] most_recent_*), never your availability date. recent: the block's heading field was just
    before this one (a plain "Start date" further down the form is your availability, not the job's)."""
    q = norm(label).rstrip("*✱ ").strip()
    exp, edu = answers.get("experience", {}), answers.get("education", {})
    if section == "employment" and re.match(r"^(company( name)?|employer( name)?)$", q):
        return exp.get("most_recent_employer", "")
    if section == "employment" and re.match(r"^(title|job title|position( title)?|role)$", q):
        return exp.get("most_recent_title", "")
    full = FULL_DATE_RE.match(q)
    if full and recent and section in ("employment", "education"):
        which = "start" if (full.group(1) or full.group(2) or "") == "start" or full.group(3) == "from" else "end"
        if section == "employment":
            d = re.match(r"\s*([A-Za-z]+ \d{4})\s*[-–—]\s*(?:([A-Za-z]+ \d{4})|present|now)?",
                         exp.get("most_recent_dates", ""), re.I)
            return "" if not d else (d.group(1) if which == "start" else d.group(2) or "")
        if which == "end":
            return edu.get("graduation", "")
        return " ".join(x for x in (edu.get("start_month", ""), edu.get("start_year", "")) if x)
    m = DATE_PART_RE.match(q)
    if not m:
        return None
    which, part = m.group(1), m.group(3)
    if section == "employment":
        d = re.match(r"\s*([A-Za-z]+)\s+(\d{4})\s*[-–—]\s*(?:([A-Za-z]+)\s+(\d{4})|present|now)?",
                     exp.get("most_recent_dates", ""), re.I)
        if not d:
            return ""
        month, year = (d.group(1), d.group(2)) if which == "start" else (d.group(3) or "", d.group(4) or "")
        return month.capitalize() if part == "month" else year
    if section == "education":
        if which == "end":
            return edu.get("graduation_month", "") if part == "month" else edu.get("graduation_year", "")
        return edu.get(f"start_{part}", "")
    return ""  # a start/end date outside a known block: don't guess


def date_parts(text):
    """(year, month, day or None) from "May 27, 2027", "September 2025", "2027-05-27", "05/27/2027" or "09/2025";
    None if there's no date."""
    m = re.search(r"\b(\d{4})-(\d{2})(?:-(\d{2}))?\b", text or "")
    if m:
        return int(m[1]), int(m[2]), int(m[3]) if m[3] else None
    m = re.search(r"\b(\d{1,2})/(?:(\d{1,2})/)?(\d{4})\b", text or "")  # 05/22/2028, 09/2025 (U.S. order)
    if m and 1 <= int(m[1]) <= 12:
        return int(m[3]), int(m[1]), int(m[2]) if m[2] else None
    for m in re.finditer(r"\b([A-Za-z]{3,9})\.?\s+(?:(\d{1,2})(?:st|nd|rd|th)?,?\s+)?(\d{4})\b", text or ""):
        mon = next((i for i, n in enumerate(MONTHS, 1) if n.startswith(m[1].lower())), None)  # "Sept" too
        if mon:
            return int(m[3]), mon, int(m[2]) if m[2] else None
    return None


RANGE_DATE_RE = re.compile(r"\b(" + "|".join(m[:3] for m in MONTHS) + r")[a-z]*\.?\s+(\d{4})\b")


def date_in_range(when, option):
    """Whether (year, month) falls in a range option: "Between December 2027 and September 2028", "Dec 2027 - Sep
    2028", "Before December 2027", "After September 2028", "May 2028 or later". Months only, no bare years."""
    ds = [(int(y), [m[:3] for m in MONTHS].index(m) + 1) for m, y in RANGE_DATE_RE.findall(option.lower())]
    o = option.lower()
    if len(ds) == 2 and re.search(r"between|from|\bto\b|[-–—]|through|until", o):
        return ds[0] <= when <= ds[1]
    if len(ds) != 1:
        return False
    d = ds[0]
    if re.search(r"or (later|after)|and (later|after)|on or after", o):
        return when >= d
    if re.search(r"or (earlier|before)|and (earlier|before)|on or before", o):
        return when <= d
    if re.search(r"\b(before|prior to|earlier than)\b", o):
        return when < d
    if re.search(r"\b(after|later than|beyond)\b", o):
        return when > d
    return False


SEASON_OF = {12: "winter", 1: "winter", 2: "winter", 3: "spring", 4: "spring", 5: "spring",
             6: "summer", 7: "summer", 8: "summer", 9: "fall", 10: "fall", 11: "fall"}


def season_match(when, option):
    """Whether (year, month) is the term an option names: May 2028 -> "Spring/Summer 2028" or "Spring 2028", never
    "Anything before Fall/Winter 2026" (a range) or a term of another year."""
    o = option.lower().replace("autumn", "fall")
    years = re.findall(r"\b(20\d\d)\b", o)
    if len(set(years)) != 1 or re.search(r"before|after|prior|earlier|later|between", o):
        return False
    seasons = re.findall(r"spring|summer|fall|winter", o)
    # January 2028 is the end of "Fall/Winter 2027", a term that starts in the fall
    year = when[0] - 1 if when[1] in (1, 2) and "fall" in seasons and "winter" in seasons else when[0]
    return int(years[0]) == year and SEASON_OF[when[1]] in seasons


TERM_START = {"winter": 1, "spring": 3, "summer": 6, "fall": 9}


def nearest_term(when, opts):
    """The option naming a term of the same year that starts within two months of (year, month): May 2028 -> "Summer
    2028" when the form offers only Summer and Winter terms. None when no term is that close."""
    best = None
    for o, n in opts:
        years = re.findall(r"\b(20\d\d)\b", n)
        if len(set(years)) != 1 or int(years[0]) != when[0] or re.search(r"before|after|prior|earlier|later|between", n):
            continue
        for sname in re.findall(r"spring|summer|fall|autumn|winter", n):
            gap = abs(TERM_START["fall" if sname == "autumn" else sname] - when[1])
            if gap <= 2 and (best is None or gap < best[0]):
                best = (gap, o)
    return best[1] if best else None


def date_for(ans, field):
    """An answer written the way a date box wants it: <input type=date> 2027-05-27, type=month 2027-05, a box whose
    hint says MM/DD/YYYY 05/27/2027. A month-only answer ("May 2028") goes in as the 1st of that month.
    Anything that isn't a date box, or an answer without a date, is returned unchanged."""
    kind, hint = field.get("type"), (field.get("placeholder") or "").strip().lower()
    part = r"(mm?|dd?|yyyy|yy)"
    pattern = hint if re.fullmatch(rf"{part}([/.\- ]{part}){{1,2}}", hint) and "y" in hint else ""
    label = (field.get("label") or "").lower()
    if not pattern:  # the label says it: "Anticipated start date (MM/YYYY)"
        m = re.search(rf"\b({part}[/.\-]{part}(?:[/.\-]{part})?)\b", label)
        pattern = m.group(1) if m and "y" in m.group(1) else ""
    words = not pattern and re.search(r"\bmonth\s*(/|and|&)\s*year\b", label)  # "(Month/Year)": May 2027
    if kind not in ("date", "month") and not pattern and not words:
        return ans
    p = date_parts(ans)
    if not p:
        return ans
    y, mo, d = p
    if words and kind not in ("date", "month"):
        return f"{MONTHS[mo - 1].capitalize()} {y}"
    d = d or 1
    if kind == "date":
        return f"{y:04d}-{mo:02d}-{d:02d}"
    if kind == "month":
        return f"{y:04d}-{mo:02d}"
    out = re.sub(r"y{4}", f"{y:04d}", pattern)
    out = re.sub(r"y{2}", f"{y % 100:02d}", out)
    out = re.sub(r"m{1,2}", f"{mo:02d}", out)
    return re.sub(r"d{1,2}", f"{d:02d}", out)


# Answers that belong in an address box: a long question that only mentions "state" or "city" ("name of the school
# district, state..." / "worked for a state education agency") isn't asking for yours.
ADDRESS_ANSWERS = {"personal.city", "personal.state", "personal.postal_code", "personal.street_address",
                   "personal.country", "personal.location"}


def answer_for(question, answers, job_ctx, options=None):
    """(rule, answer, fallback) for a question, or (None, None, None). options: a choice question's choices; a rule
    whose answer isn't one of them ("Do you agree with the terms" that mentions on-site work) gives way to the next."""
    q = norm(question).rstrip("*✱ ").strip()
    if not q:
        return None, None, None
    long = len(q.split()) > 10
    for rule in answers.get("rule", []):
        if long and rule.get("answer") in ADDRESS_ANSWERS:
            continue
        if re.search(rule["match"], q):
            if options:
                a, fb = resolve(answers, rule, job_ctx)
                if a and not is_skip(a) and not pick_option(a, options) and not (fb and pick_option(fb, options)):
                    continue
            if (rule.get("answer") in ("experience.most_recent_employer", "experience.most_recent_title")
                    and re.search(r"\bcurrent", q) and not re.search(r"most recent|previous|last", q)
                    and norm(answers.get("experience", {}).get("currently_employed", "")) == "no"):
                return rule, "SKIP", ""  # you're a student now: no current employer
            return (rule, *resolve(answers, rule, job_ctx))
    return None, None, None


def is_skip(ans):
    a = norm(ans)
    return a == "skip" or any(d in a for d in DECLINE) or a == "prefer not to say"


def address_for(manifest, job, answers):
    """The [address.*] in answers.toml for this job, matching the city the resume header used: the first one whose
    `match` (a regex) fits the job's city, else the one marked `default = true`, else the first. Without any `match`
    keys, the Seattle / San Jose / Boston rule for answers files made before the setup questionnaire."""
    where = norm(manifest.get("location_city_used") or job.get("location", ""))
    book = answers["address"]
    key = next((k for k, a in book.items() if a.get("match") and re.search(a["match"], where, re.I)), None)
    if key is None and not any(a.get("match") for a in book.values()) and {"seattle", "san_jose", "boston"} <= set(book):
        key = "boston" if ("boston" in where or ", ma" in where or "massachusetts" in where) else \
              "san_jose" if ("san jose" in where or ", ca" in where or "california" in where) else "seattle"
    if key is None:
        key = next((k for k, a in book.items() if a.get("default")), next(iter(book)))
    addr = dict(answers["address"][key])
    addr["location"] = f"{addr['city']}, {addr['state_code']}"
    addr["full_address"] = f"{addr['street_address']}, {addr['city']}, {addr['state_code']} {addr['postal_code']}"
    return key, addr


DEGREE_LEVELS = [("doctor", r"\bdoctor|\bph\.?\s?d\b"), ("master", r"\bmaster|\bm\.?(s|sc|eng|a|ba)\.?(\s|$|\))"),
                 ("bachelor", r"\bbachelor|\bb\.?(s|sc|tech|e|a)\.?(\s|$|\))"), ("associate", r"\bassociate")]


def office_choice(m, j):
    """(the office to pick, a fallback) for "Which office location are you most interested in?": the city on this job's
    tailored resume, else the first place the posting lists."""
    first = re.split(r"\s*[;|/]\s*|\s+or\s+", (j.get("location") or "").strip())[0]
    return m.get("location_city_used") or "", first


def degree_level(text):
    return next((lvl for lvl, rx in DEGREE_LEVELS if re.search(rx, text)), None)


# "Select...", "Choose one", "-- Please select --": a dropdown's placeholder, not a choice ("Choose not to disclose" is one)
PLACEHOLDER_RE = re.compile(r"^(-+\s*)?(please )?(select|choose|pick)( one| an option| an answer| from the list)?\s*[.…:]*(\s*-+)?$")


US_STATES = {"alabama": "al", "alaska": "ak", "arizona": "az", "arkansas": "ar", "california": "ca", "colorado": "co",
             "connecticut": "ct", "delaware": "de", "district of columbia": "dc", "florida": "fl", "georgia": "ga", "hawaii": "hi",
             "idaho": "id", "illinois": "il", "indiana": "in", "iowa": "ia", "kansas": "ks", "kentucky": "ky", "louisiana": "la",
             "maine": "me", "maryland": "md", "massachusetts": "ma", "michigan": "mi", "minnesota": "mn", "mississippi": "ms",
             "missouri": "mo", "montana": "mt", "nebraska": "ne", "nevada": "nv", "new hampshire": "nh", "new jersey": "nj",
             "new mexico": "nm", "new york": "ny", "north carolina": "nc", "north dakota": "nd", "ohio": "oh", "oklahoma": "ok",
             "oregon": "or", "pennsylvania": "pa", "rhode island": "ri", "south carolina": "sc", "south dakota": "sd",
             "tennessee": "tn", "texas": "tx", "utah": "ut", "vermont": "vt", "virginia": "va", "washington": "wa",
             "west virginia": "wv", "wisconsin": "wi", "wyoming": "wy"}


def pick_option(answer, options):
    """Best option for an answer: exact, a U.S. state by name or code, yes/no, decline wording, degree level, then word
    overlap."""
    a = norm(answer)
    opts = [(o, norm(o)) for o in options if norm(o) and not PLACEHOLDER_RE.match(norm(o))]
    for o, n in opts:
        if n == a:
            return o
    code = US_STATES.get(a) or (a if a in US_STATES.values() else None)
    if code:  # "Washington" on a list of "AK, AL, ... WA" (Oracle), or "WA" on a list of names
        name = next((s for s, c in US_STATES.items() if c == code), "")
        for o, n in opts:
            if n in (code, name) or re.fullmatch(rf"{code}\s*[-–(]\s*{name}\)?|{name}\s*[-–(]\s*{code}\)?", n):
                return o
    when = date_parts(answer) if re.search(r"\d{4}", a) else None
    if when:  # a month box or a year box: "May 2028" -> "May" / "05" / "2028"
        y, mo, _ = when
        month = MONTHS[mo - 1]
        for o, n in opts:
            if n in (str(y), month, month[:3], f"{mo:02d}", str(mo)):
                return o
        for o, n in opts:  # a range: "Between December 2027 and September 2028", "Before December 2027"
            if date_in_range((y, mo), n):
                return o
        for o, n in opts:  # a term: "Spring/Summer 2028" for May 2028
            if season_match((y, mo), n):
                return o
        near = nearest_term((y, mo), opts)  # no Spring on a list of "Summer 2028 / Winter 2028": the closest term
        if near:
            return near
    lvl = degree_level(a)
    if lvl:  # "Master of Science" -> "Master's Degree" (or "Master of Science (M.S.)"), never an MBA
        words_of = lambda x: {w for w in re.findall(r"[a-z]+", x) if len(w) > 1} - {"degree", "of", "in", "the"}
        aw = words_of(a)
        cands = [(o, n) for o, n in opts if degree_level(n) == lvl]
        # a Bachelor of Technology / Science / Engineering is never "Bachelor of Arts" (unless that's the answer)
        arts = lambda n: "arts" in words_of(n) and "arts" not in aw
        if cands:
            return min(cands, key=lambda c: (arts(c[1]), len(words_of(c[1]) - aw), -len(words_of(c[1]) & aw)))[0]
    if a in ("yes", "no"):
        for o, n in opts:
            if re.match(rf"{a}\b", n):
                return o
    same_as = {"male": "man", "female": "woman", "man": "male", "woman": "female"}.get(a)
    if same_as:  # "Male" on a list of "Man / Woman / Non-binary"
        for o, n in opts:
            if n == same_as:
                return o
    if a == "no":  # "Are you a former employee? If so, which company?" with no plain No: it doesn't apply to you
        for o, n in opts:
            if re.match(r"(not applicable|n/?a|none( of (the|these) above)?|no affiliation|not affiliated|neither)$", n):
                return o
    if any(d in a for d in DECLINE):
        for o, n in opts:
            if any(d in n for d in DECLINE):
                return o
    words = set(re.findall(r"[a-z0-9]+", a))
    best, best_score = None, 0.0
    for o, n in opts:
        ow = set(re.findall(r"[a-z0-9]+", n))
        if not ow:
            continue
        score = len(words & ow) / max(len(words), 1)
        if a in n or n in a:
            score += 0.5
        if score > best_score:
            best, best_score = o, score
    if best_score >= 0.6:
        return best
    first = re.match(r"(yes|no)\b", a)
    if first:  # long answer like "No, I do not have..." vs plain Yes/No options
        for o, n in opts:
            if n == first.group(1):
                return o
    return None


# Set by auto_apply to highlight each field and update the dashboard's live browser view.
FIELD_HOOK = None


def _hook(loc, label):
    if FIELD_HOOK:
        try:
            FIELD_HOOK(loc, label)
        except Exception:
            pass


# A phone box with its own country-code picker beside it (Greenhouse "Country +1", intl-tel-input flags...)
CODE_PICKER_JS = r"""e => {
  let c = e.parentElement;
  for (let d = 0; c && d < 4; d++, c = c.parentElement) {
    // stop once the group holds other fields too: that's the form, not the phone widget
    const others = [...c.querySelectorAll('input:not([type=hidden]), textarea')].filter(x => x !== e && !x.closest('[role=combobox]') && x.getAttribute('role') !== 'combobox');
    if (others.length > 0) break;
    for (const x of c.querySelectorAll('select, [role=combobox], button, [class*=country], [class*=flag], [class*=iti], [class*=dial]')) {
      if (x === e || x.contains(e)) continue;
      const t = (x.innerText || x.value || '') + ' ' + (x.className || '') + ' ' + (x.getAttribute('aria-label') || '');
      if (/\+\s?\d{1,3}\b|country|flag|\biti\b|dial/i.test(t)) return true;
    }
  }
  return false;
}"""


SUGGESTIONS = ".dropdown-location, .pac-item, [role=listbox] [role=option], [class*=autocomplete] li, [class*=suggestion]"


def pick_suggestion(frame, loc, ans):
    """A location box that only accepts a city picked from its suggestions (Lever, Google Places): type it key
    by key, then click the closest suggestion ("San Jose, CA, USA"). A plain box just keeps the typed text."""
    loc.fill("")
    loc.type(ans, delay=35)
    frame.wait_for_timeout(1500)
    sug = frame.locator(SUGGESTIONS)
    texts = []
    for i in range(min(sug.count(), 10)):
        try:
            if sug.nth(i).is_visible():
                texts.append((i, sug.nth(i).inner_text().strip().split("\n")[0]))
        except Exception:
            pass
    choice = pick_option(ans, [t for _, t in texts]) if texts else None
    if choice:
        sug.nth(next(i for i, t in texts if t == choice)).click()
        frame.wait_for_timeout(400)
    return choice


def choose_in_combobox(frame, loc, ans, seen=None):
    """Searchable dropdown (newer Greenhouse/Ashby forms): type, then click the best option. When the full answer
    finds nothing ("Master of Science" on a list of "Master's Degree"...), search with its first word, then look
    through every option ("May 2028" on "Between December 2027 and September 2028"). Nothing fits: the search is
    cleared and nothing is chosen (Enter would pick whatever the search left first: "No" -> "I don't know").
    seen: gets every option shown, so the caller can try an answer that fits them."""
    loc.click()
    for query in dict.fromkeys([ans, ans.split()[0] if ans.split() else ans, ""]):
        loc.fill(query)
        frame.wait_for_timeout(600)
        opts = frame.locator("[role=option]")
        texts = [t.strip() for t in opts.all_inner_texts()] if opts.count() else []
        texts = [t for t in texts if not re.match(r"no (options|results)", t, re.I)]
        if seen is not None:
            seen.extend(t for t in texts if t not in seen)
        choice = pick_option(ans, texts) if texts else None
        if choice:  # click the exact match ("Male", not "Female")
            opts.nth([t.strip() for t in opts.all_inner_texts()].index(choice)).click()
            return choice
    loc.fill("")
    loc.evaluate("e => e.blur()")  # closes the list without choosing (never Escape: some forms are pop-ups)
    return None


def group_key(f):
    """Which question a radio / checkbox / button choice belongs to. Radios share a name; checkboxes in a "select all
    that apply" list each have their own name (Ashby names them after the choice), so those go by their question."""
    if f["type"] == "checkbox" and f["label"] and f["label"] != f.get("option"):
        return ("checkbox", f["label"])
    return (f["name"] or f["label"], f["label"])


def choice_parts(ans):
    """"Python; Java; SQL" -> the choices to tick in a select-all-that-apply list."""
    return [x.strip() for x in str(ans).split(";") if x.strip()]


def upload_kind(f):
    """What an upload box is for: "resume", "cover", "photo", or "" (can't tell; one that takes PDFs gets the resume if
    none has been uploaded yet)."""
    text = norm(f"{f.get('label', '')} {f.get('hint', '')} {f.get('name', '')}")
    accept = (f.get("accept") or "").lower()
    if re.search(r"photo|avatar|picture|headshot|image|portrait", text) or (accept and not re.search(r"pdf|doc|\*", accept)):
        return "photo"
    if "cover" in text:
        return "cover"
    if re.search(r"resume|\bcv\b|curriculum", text):
        return "resume"
    return ""


def tick(frame, el):
    """Tick a radio or checkbox. Custom-styled ones hide the real input: when ticking it doesn't work, click it in the
    page, then its label."""
    try:
        el.check(force=True, timeout=3000)
        return
    except Exception:
        pass
    el.evaluate("e => e.click()")
    if not el.is_checked():
        el.evaluate("e => (e.id && document.querySelector(`label[for='${CSS.escape(e.id)}']`) || e.closest('label') || e.parentElement).click()")
    if not el.is_checked():
        raise RuntimeError("it didn't stay ticked")


def close_list(loc):
    """Close a dropdown without choosing. Not with Escape: on a form shown in a pop-up (Recruitee) Escape closes the
    whole form. Click the dropdown again, then Tab away."""
    for act in (lambda: loc.click(timeout=2000), lambda: loc.press("Tab")):
        try:
            if not loc.evaluate(LIST_OPEN_JS, timeout=1000):
                return
            act()
        except Exception:
            pass


# Whether a dropdown's list is open: aria-expanded, or (Duolingo, which doesn't set it) the list it controls is showing
LIST_OPEN_JS = """e => { const x = e.getAttribute('aria-expanded'); if (x !== null) return x === 'true';
  const l = document.getElementById(e.getAttribute('aria-controls') || '');
  return !!(l && l.getBoundingClientRect().height && l.querySelector('[role=option]')); }"""


def pick_listbox(frame, loc, f, answers, job_ctx, log, learned=None, given=None):
    """A custom dropdown: open it, read its choices, answer from the rule that fits them, click the choice.
    given: the answer an Education / Employment block already knows ("End date month": May), "" = left for you."""
    label = f["label"]
    try:
        try:
            loc.click(timeout=3000)
        except Exception:  # something sits over it (a sticky bar): click it anyway, then in the page itself
            try:
                loc.click(timeout=2000, force=True)
            except Exception:
                loc.evaluate("e => e.click()")
        frame.wait_for_timeout(700)
        own = loc.get_attribute("aria-controls")  # the list this dropdown opened, when it says
        opts = frame.locator(f'[id="{own}"] [role=option]') if own and frame.locator(f'[id="{own}"] [role=option]').count() \
            else frame.locator('[role=option]')
        texts = [t.strip() for t in opts.all_inner_texts()]
        rule, ans, fallback = ({"answer": "form block"}, given, None) if given else answer_for(label, answers, job_ctx, texts or None)
        if rule is None and label:
            hit = memory.lookup(label, texts, learned)
            if hit:
                rule, ans, fallback = {"answer": "learned from you"}, hit["a"], ""
                log.setdefault("learned", []).append(label)
        choice = (pick_option(ans, texts) or (fallback and pick_option(fallback, texts))) if rule is not None and ans else None
        if choice:
            opts.nth(texts.index(choice)).click()
            frame.wait_for_timeout(200)
            close_list(loc)  # a "mark all that apply" list stays open, and the next dropdown would read its choices
            log["filled"].append((label, choice))
            _hook(loc, f"{label}: {choice}")
            return choice
        close_list(loc)
        if rule is None:
            log["unmatched"].append(label)
        elif not f["required"]:  # optional, and none of the choices fits: left blank
            log["skipped"].append(label)
        else:
            log["todo"].append((label, f"no option matches '{ans}'"))
    except Exception as e:
        log["todo"].append((label, f"couldn't open the dropdown ({type(e).__name__})"))
    return None


def same_text(shown, typed):
    """The box still holds what was typed, maybe reformatted by the form ("5555550100" -> "(555) 555-0100")."""
    flat = lambda x: re.sub(r"[\W_]+", "", str(x or "")).lower()
    return flat(shown) == flat(typed)


def scan(frame):
    """SCAN_JS fields, each with its position among fields of the same kind and label (to find it again)."""
    fields, count = frame.evaluate(SCAN_JS), {}
    for f in fields:
        k = (f["type"], f["label"], f.get("option", ""))
        f["nth"] = count.get(k, 0)
        count[k] = f["nth"] + 1
    return fields


def field_key(f):
    return f["type"], f["label"], f.get("option", ""), f.get("nth", 0)


SETTLE_JS = r"""() => [...document.querySelectorAll('input, select, textarea')].map(e => (e.name || e.id || e.type) + '=' + (e.value || '')).join('|')
  + '#' + document.querySelectorAll('[aria-busy="true"], [class*="spinner"], [class*="Spinner"], [class*="loading"]').length"""


def settle(frame, most_ms=20000):
    """Wait while a form re-draws itself after an upload (Ashby and Greenhouse read the resume and fill the form from
    it): until its fields have stopped changing for 1.5 s, at most most_ms."""
    last, same, waited = None, 0, 0
    frame.wait_for_timeout(1000)
    while waited < most_ms:
        try:
            sig = frame.evaluate(SETTLE_JS)
        except Exception:
            return
        same = same + 1 if sig == last else 0
        if same >= 3:
            return
        last = sig
        frame.wait_for_timeout(500)
        waited += 500


class Fields:
    """Where each field is now. A form that re-draws itself (resume parsing, address lookups) replaces its inputs and
    loses Job Hunter's data-jh tags: the field is then found again by its kind, label and position, and every tag is
    refreshed together, so nothing is ever typed into the wrong box."""

    def __init__(self, frame, fields):
        self.frame, self.ids = frame, {field_key(f): f["id"] for f in fields}

    def __call__(self, f):
        loc = self.frame.locator(f'[data-jh="{self.ids.get(field_key(f), f["id"])}"]')
        try:
            if loc.count():
                return loc
            self.ids = {field_key(g): g["id"] for g in scan(self.frame)}
        except Exception:
            return loc
        return self.frame.locator(f'[data-jh="{self.ids.get(field_key(f), "missing")}"]')


def fill_frame(frame, answers, job_ctx, files, log):
    try:
        fields = scan(frame)
    except Exception:
        return
    where = Fields(frame, fields)

    # Uploads first: newer Greenhouse and Ashby forms read the resume and fill (or blank) name, email, education...
    # from it, re-drawing the form. Typed answers go in after that has settled, and are checked again at the end.
    uploaded = False
    uploads = sorted((f for f in fields if f["type"] == "file"), key=lambda f: upload_kind(f) != "resume")
    for f in uploads:
        label, loc = f["label"], where(f)
        kind = upload_kind(f)
        try:
            if kind == "photo":  # a photo / avatar box: your resume never goes there
                log["skipped"].append(label or "photo")
                continue
            lab = norm(label)
            path = files["cover"] if kind == "cover" else files["resume"] if (kind == "resume" or (kind == "" and not log["resume_done"])) else None
            if not path and "cover" in lab:
                log["todo"].append((label or "Cover letter", "no cover letter PDF for this job: add it yourself"))
            if path:
                loc.set_input_files(path)
                uploaded = True
                log["filled"].append((label or "file upload", Path(path).name))
                _hook(loc, f"Uploaded {Path(path).name}")
                if path == files["resume"]:
                    log["resume_done"] = True
        except Exception as e:
            log["todo"].append((label or "file upload", f"couldn't upload ({type(e).__name__})"))
    if uploaded:
        settle(frame)
        try:
            fields = scan(frame)  # the re-drawn form
        except Exception:
            return
        where = Fields(frame, fields)
    fields = [f for f in fields if f["type"] != "file"]

    groups = {}
    for f in fields:
        if f["type"] in ("radio", "checkbox", "button"):
            groups.setdefault(group_key(f), []).append(f)
    typed, kept, section, section_at = [], [], None, 0
    learned = memory.load()
    for n, f in enumerate(fields):
        lab0 = norm(f["label"]).rstrip("*✱ ").strip()
        for name, rx in SECTION_RE.items():
            if rx.match(lab0):
                section, section_at = name, n
        label = f["label"]
        try:
            if f["type"] in ("radio", "checkbox", "button"):
                continue
            loc = where(f)
            if f["type"] == "listbox":
                if not f["value"]:
                    sec = section_answer(label, section, answers, recent=n - section_at <= 10)
                    pick_listbox(frame, loc, f, answers, job_ctx, log, learned, given=sec)
                continue
            sec = section_answer(label, section, answers, recent=n - section_at <= 10)
            rule, ans, fallback = ({"answer": f"{section or 'form'} block"}, sec, None) if sec is not None \
                else answer_for(label, answers, job_ctx, [o for o in f["options"] if norm(o)] or None)
            if sec == "":
                log["todo"].append((label, "your answers don't say: fill it yourself"))
                continue
            if rule is None and label and not f["value"]:  # no rule: how you answered it last time, if you have
                hit = memory.lookup(label, f["options"], learned)
                if hit:
                    rule, ans, fallback = {"answer": "learned from you"}, hit["a"], ""
                    log.setdefault("learned", []).append(label)
            if rule is None:
                if label and not f["value"]:
                    log["unmatched"].append(label)
                continue
            if not ans or ans.upper().startswith("TODO"):
                log["todo"].append((label, rule.get("answer", rule.get("special", ""))))
                continue
            is_choice = f["type"] == "select-one" or f["options"] or f["role"] == "combobox"
            if is_skip(ans) and not is_choice:
                if not (f["required"] and fallback):
                    if uploaded and f["value"] and f["type"] in ("text", "textarea", ""):
                        loc.fill("")  # the form read it from your resume ("Current company: Acme"); yours says blank
                    log["skipped"].append(label)
                    continue
                ans = fallback
            if f["type"] == "number":
                ans = re.sub(r"[^0-9.]", "", ans)
            if f["type"] == "select-one" or f["options"]:
                opt = pick_option(ans, f["options"]) or (fallback and pick_option(fallback, f["options"]))
                if not opt and norm(ans) == "skip":
                    (log["todo"].append((label, "required; pick a range yourself")) if f["required"]
                     else log["skipped"].append(label))
                    continue
                if opt:
                    loc.select_option(label=opt)
                    log["filled"].append((label, opt))
                    _hook(loc, f"{label}: {opt}")
                else:
                    log["todo"].append((label, f"no option matches '{ans}'"))
            elif f["role"] == "combobox":
                if norm(ans) == "skip":
                    if not fallback:
                        log["skipped"].append(label)
                        continue
                    ans = fallback
                seen = []
                choice = choose_in_combobox(frame, loc, ans, seen) or (fallback and choose_in_combobox(frame, loc, fallback))
                if not choice and seen:  # the rule's answer isn't one of the choices: a rule that fits them
                    r2, a2, fb2 = answer_for(label, answers, job_ctx, seen)
                    if r2 is not None and r2 is not rule and a2 and not is_skip(a2):
                        choice = choose_in_combobox(frame, loc, a2) or (fb2 and choose_in_combobox(frame, loc, fb2))
                if choice:
                    log["filled"].append((label, choice))
                    _hook(loc, f"{label}: {choice}")
                else:  # left empty for you, never a guess
                    log["todo"].append((label, f"no option matches '{ans}'" + (f" (choices: {', '.join(seen[:8])})" if seen else "")))
            elif f["value"] and f["type"] in ("text", "email", "tel", "textarea", "") and same_text(f["value"], ans):
                kept.append((f, label, ans))  # already yours (read from the resume, or a saved draft): watched like typed ones
            elif not f["value"] or (uploaded and str(rule.get("answer", "")).split(".")[0] in ("personal", "education", "experience")
                                    and norm(f["value"]) != norm(ans)):  # read from the resume differently: yours wins
                if rule.get("answer") == "personal.phone" and loc.evaluate(CODE_PICKER_JS):
                    # the form picks the country code itself: type the number without +1
                    ans = answers["personal"].get("phone_digits") or re.sub(r"\D", "", ans)[-10:]
                if re.search(r"location|city", norm(label)):
                    if pick_suggestion(frame, loc, ans):  # typed it; picked "San Jose, CA, USA" if offered
                        ans = loc.input_value()  # keep the picked suggestion, don't retype over it
                else:
                    ans = date_for(ans, f)  # 2027-05-27 in a date box, 05/27/2027 where it says MM/DD/YYYY
                    loc.fill(ans)
                typed.append((f, label, ans))
                log["filled"].append((label, ans))
                _hook(loc, f"{label}: {ans}")
        except Exception as e:
            log["todo"].append((label, f"couldn't fill ({type(e).__name__})"))

    # A form that re-renders (resume parsing, address lookups, a saved draft coming back) can wipe typed text, or
    # answers that were already there: put them back once, after it has stopped changing.
    if uploaded and (typed or kept):
        settle(frame, most_ms=8000)
    elif typed or kept:
        frame.wait_for_timeout(800)
    for f, label, ans in typed + kept:
        try:
            loc = where(f)
            # a search-and-pick dropdown empties its typing box once an option is chosen: that's not "cleared"
            if loc.evaluate("e => !!(e.getAttribute('aria-autocomplete') || e.closest('[role=combobox],[class*=select__],[class*=Select]'))"):
                continue
            if not same_text(loc.input_value(), ans):
                if re.search(r"location|city", norm(label)) and f["type"] != "textarea":
                    pick_suggestion(frame, loc, ans)  # a city box takes a picked suggestion, not just typing
                else:
                    loc.fill(ans)
                frame.wait_for_timeout(500)
                if not loc.input_value().strip():
                    log["todo"].append((label, "the form keeps clearing it; type it yourself"))
                elif (label, ans) not in log["filled"]:
                    log["filled"].append((label, loc.input_value()))
        except Exception:
            pass

    for (_, question), opts in groups.items():
        if opts[0]["type"] == "button" and len(opts) < 2:
            continue  # a lone button is a control, not a choice
        if len(opts) == 1 and opts[0]["type"] == "checkbox" and opts[0]["option"]:
            # a box that states a fact about you ("Still Student?", "I currently work here"): ticked when your answer
            # is Yes, left empty when it's No. Consent / attestation boxes are never ticked here.
            r1, a1, _ = answer_for(opts[0]["option"], answers, job_ctx)
            if r1 is not None and not r1.get("text") and norm(a1 or "") in ("yes", "no"):
                if norm(a1) == "yes" and not opts[0]["checked"]:
                    try:
                        el = where(opts[0])
                        el.check(force=True)
                        log["filled"].append((opts[0]["option"], "checked"))
                        _hook(el, f"{opts[0]['option']}: checked")
                    except Exception as e:
                        log["todo"].append((opts[0]["option"], f"couldn't tick it ({type(e).__name__})"))
                continue
        rule, ans, fallback = answer_for(question, answers, job_ctx, [o["option"] for o in opts])
        if rule is None and question and not any(o["checked"] for o in opts):
            hit = memory.lookup(question, [o["option"] for o in opts], learned)
            if hit:
                rule, ans, fallback = {"answer": "learned from you"}, hit["a"], ""
                log.setdefault("learned", []).append(question)
        if rule is None and not any(o["checked"] for o in opts) and len(opts) > 1:
            rule, ans, fallback = answer_for(" ".join(o["option"] for o in opts[:2]), answers, job_ctx)
            if rule is not None and not (pick_option(ans or "", [o["option"] for o in opts])
                                         or pick_option(fallback or "", [o["option"] for o in opts])):
                rule = None  # the choices mention something, but none of them is your answer
        if rule is None:
            if question and not any(o["checked"] for o in opts):
                log["unmatched"].append(question)
            continue
        if not ans or ans.upper().startswith("TODO"):
            log["todo"].append((question, rule.get("answer", "")))
            continue
        # single consent/attestation checkboxes are left for you on purpose
        if len(opts) == 1 and opts[0]["type"] == "checkbox":
            continue
        labels = [o["option"] for o in opts]
        if opts[0]["type"] == "checkbox" and len(choice_parts(ans)) > 1:  # select all that apply
            picks = [o for o in opts if o["option"] in {pick_option(x, labels) for x in choice_parts(ans)}]
            for o in picks:
                try:
                    where(o).check(force=True)
                except Exception as e:
                    log["todo"].append((question, f"couldn't tick '{o['option']}' ({type(e).__name__})"))
            if picks:
                log["filled"].append((question, "; ".join(o["option"] for o in picks)))
                continue
        opt = pick_option(ans, labels) or (fallback and pick_option(fallback, labels))
        if not opt:  # "Phone" above "Yes - I consent to receiving text messages": the choices say what's asked
            r2, a2, f2 = answer_for(" ".join(labels[:2]), answers, job_ctx)
            if r2 is not None and a2:
                opt = pick_option(a2, labels) or (f2 and pick_option(f2, labels))
                ans = a2 if opt else ans
        if not opt and is_skip(ans) and not any(o["required"] for o in opts):
            log["skipped"].append(question)
            continue
        target = next((o for o in opts if o["option"] == opt), None)
        if target:
            try:
                el = where(target)
                el.click() if target["type"] == "button" else tick(frame, el)
                log["filled"].append((question, opt))
                _hook(el, f"{question}: {opt}")
            except Exception as e:
                log["todo"].append((question, f"couldn't click '{opt}' ({type(e).__name__})"))
        else:
            log["todo"].append((question, f"no option matches '{ans}'"))


def plan_answers(fields, answers, job_ctx, uploaded=False):
    """The same choices fill_frame makes, as steps for the Chrome extension to carry out in your own browser:
    {"steps": [{"id", "do", "label", ...}], "todo": [(label, why)], "unmatched": [label], "skipped": [label]}.
    do: upload (file "resume"/"cover"), fill, select, combobox / listbox (pick in the page, see pick_for), check, click.
    Consent and attestation boxes are left for you, as in fill_frame. uploaded: the files went in already (the form
    was scanned again after re-drawing itself)."""
    steps, log = [], {"todo": [], "unmatched": [], "skipped": []}
    have_resume = uploaded
    for f in sorted((f for f in fields if f["type"] == "file"), key=lambda f: upload_kind(f) != "resume"):
        kind, lab = upload_kind(f), norm(f["label"])
        if uploaded or kind == "photo":
            continue
        which = "cover" if kind == "cover" else "resume" if (kind == "resume" or (kind == "" and not have_resume)) else None
        if which == "cover" and not job_ctx.get("has_cover"):
            log["todo"].append((f["label"] or "Cover letter", "no cover letter PDF for this job: add it yourself"))
        elif which:
            steps.append({"id": f["id"], "do": "upload", "file": which, "label": f["label"] or "file upload"})
            have_resume = have_resume or which == "resume"
        elif "cover" in lab:
            log["todo"].append((f["label"] or "Cover letter", "no cover letter PDF for this job: add it yourself"))
    fields = [f for f in fields if f["type"] != "file"]
    groups, section, section_at = {}, None, 0
    learned = memory.load()
    for n, f in enumerate(fields):
        lab0 = norm(f["label"]).rstrip("*✱ ").strip()
        for name, rx in SECTION_RE.items():
            if rx.match(lab0):
                section, section_at = name, n
        label = f["label"]
        if f["type"] == "password":
            continue  # never typed: signing in or making an account is yours
        if f["type"] in ("radio", "checkbox", "button"):
            groups.setdefault(group_key(f), []).append(f)
            continue
        sec = section_answer(label, section, answers, recent=n - section_at <= 10)
        rule, ans, fallback = ({"answer": f"{section or 'form'} block"}, sec, None) if sec is not None \
            else answer_for(label, answers, job_ctx, [o for o in f["options"] if norm(o)] or None)
        if sec == "":
            log["todo"].append((label, "your answers don't say: fill it yourself"))
            continue
        if rule is None and label and not f["value"]:
            hit = memory.lookup(label, f["options"], learned)
            if hit:
                rule, ans, fallback = {"answer": "learned from you"}, hit["a"], ""
        if rule is None:
            if label and not f["value"]:
                log["unmatched"].append(label)
            continue
        if not ans or ans.upper().startswith("TODO"):
            log["todo"].append((label, rule.get("answer", rule.get("special", ""))))
            continue
        is_choice = f["type"] == "select-one" or f["options"] or f["role"] in ("combobox", "listbox")
        search = None
        if is_choice and (rule.get("answer") in ("personal.phone", "personal.phone_country") or re.search(r"country code|dial(ling)? code", norm(label))):
            # a dropdown beside the phone box is its country code, never the number: "United States (+1)" picks
            # "+1 (United States)", and the list is searched by the country's name
            pc = answers.get("personal", {}).get("phone_country", "")
            if pc:
                ans, fallback, search = pc, "", re.sub(r"\s*\(.*?\)", "", pc).strip()
        if is_skip(ans) and not is_choice:
            if not (f["required"] and fallback):
                log["skipped"].append(label)
                continue
            ans = fallback
        if f["type"] == "number":
            ans = re.sub(r"[^0-9.]", "", ans)
        if f["type"] == "select-one" or f["options"]:
            opt = pick_option(ans, f["options"]) or (fallback and pick_option(fallback, f["options"]))
            if opt:
                steps.append({"id": f["id"], "do": "select", "value": opt, "label": label})
            elif norm(ans) == "skip":
                (log["todo"].append((label, "required; pick a range yourself")) if f["required"] else log["skipped"].append(label))
            else:
                log["todo"].append((label, f"no option matches '{ans}'"))
        elif f["role"] in ("combobox", "listbox"):
            if f["type"] == "listbox" and f["value"]:
                continue  # already chosen
            if norm(ans) == "skip" and not fallback:
                log["skipped"].append(label)
                continue
            step = {"id": f["id"], "do": "listbox" if f["type"] == "listbox" else "combobox", "label": label,
                    "value": fallback if norm(ans) == "skip" else ans, "alt": fallback or ""}
            if search:
                step["search"] = search
            if rule.get("answer") == "personal.city":  # type "Seattle", pick "Seattle, King, WA" (never "Seattle, Kitsap, WA")
                p = answers["personal"]
                step.update(search=ans, alt=ans, value=", ".join(x for x in (p.get("city"), p.get("county"), p.get("state_code")) if x))
            steps.append(step)
        elif f["value"] and same_text(f["value"], ans):
            continue  # already yours
        elif not f["value"] or (uploaded and str(rule.get("answer", "")).split(".")[0] in ("personal", "education", "experience")):
            step = {"id": f["id"], "do": "fill", "label": label, "value": date_for(ans, f),
                    "suggest": bool(re.search(r"location|city", norm(label)))}
            if step["suggest"] and rule.get("answer") == "personal.city":  # type "Seattle", pick "Seattle, King, WA"
                p = answers["personal"]
                step["pick"] = ", ".join(x for x in (p.get("city"), p.get("county"), p.get("state_code")) if x)
            if rule.get("answer") == "personal.phone":  # the page checks for a country-code picker (CODE_PICKER_JS)
                step["digits"] = answers["personal"].get("phone_digits") or re.sub(r"\D", "", ans)[-10:]
            steps.append(step)
    for (_, question), opts in groups.items():
        if opts[0]["type"] == "button" and len(opts) < 2:
            continue
        if len(opts) == 1 and opts[0]["type"] == "checkbox" and opts[0]["option"]:
            r1, a1, _ = answer_for(opts[0]["option"], answers, job_ctx)
            if r1 is not None and not r1.get("text") and norm(a1 or "") == "yes" and not opts[0]["checked"]:
                steps.append({"id": opts[0]["id"], "do": "check", "label": opts[0]["option"], "value": "checked"})
            continue
        if any(o["checked"] for o in opts):
            continue
        labels = [o["option"] for o in opts]
        rule, ans, fallback = answer_for(question, answers, job_ctx, labels)
        if rule is None and question:
            hit = memory.lookup(question, labels, learned)
            if hit:
                rule, ans, fallback = {"answer": "learned from you"}, hit["a"], ""
        if rule is None and len(opts) > 1:
            rule, ans, fallback = answer_for(" ".join(labels[:2]), answers, job_ctx)
            if rule is not None and not (pick_option(ans or "", labels) or pick_option(fallback or "", labels)):
                rule = None
        if rule is None:
            if question:
                log["unmatched"].append(question)
            continue
        if not ans or ans.upper().startswith("TODO"):
            log["todo"].append((question, rule.get("answer", "")))
            continue
        if len(opts) == 1 and opts[0]["type"] == "checkbox":
            continue  # consent / attestation: yours to tick
        if opts[0]["type"] == "checkbox" and len(choice_parts(ans)) > 1:
            picks = {pick_option(x, labels) for x in choice_parts(ans)}
            ticks = [{"id": o["id"], "do": "check", "label": question, "value": o["option"]} for o in opts if o["option"] in picks]
            if ticks:
                steps += ticks
                continue
        opt = pick_option(ans, labels) or (fallback and pick_option(fallback, labels))
        if not opt:
            r2, a2, f2 = answer_for(" ".join(labels[:2]), answers, job_ctx)
            if r2 is not None and a2:
                opt = pick_option(a2, labels) or (f2 and pick_option(f2, labels))
        if not opt and is_skip(ans) and not any(o["required"] for o in opts):
            log["skipped"].append(question)
            continue
        target = next((o for o in opts if o["option"] == opt), None)
        if target:
            steps.append({"id": target["id"], "do": "click" if target["type"] == "button" else "check",
                          "label": question, "value": opt})
        else:
            log["todo"].append((question, f"no option matches '{ans}'"))
    return {"steps": steps, **log}


def pick_for(label, value, alt, options, answers, job_ctx):
    """Which of a dropdown's choices (read in the page once it's open) to pick for this answer, or None. As in
    fill_frame: the answer, its fallback, then a rule that fits these choices."""
    opt = pick_option(value or "", options) or (alt and pick_option(alt, options))
    if not opt:
        r2, a2, fb2 = answer_for(label, answers, job_ctx, options)
        if r2 is not None and a2 and not is_skip(a2):
            opt = pick_option(a2, options) or (fb2 and pick_option(fb2, options))
    return opt or None


def write_answers(folder, job, log, outcome="", sent=None):
    """answers_used.md in the job folder: every question and what was filled in. sent: the rows read from the form
    when it was sent (memory.write_sent), so the record shows your own typing in the browser too."""
    lines = [f"# Answers for {job.get('title', '')} @ {job.get('company', '')}", "",
             f"Link: {job.get('url', '')}  ", f"Saved: {datetime.now():%b %d, %Y %I:%M %p}"
             + (f" · Outcome: {outcome}" if outcome else ""), ""]
    md = lambda x: str(x).replace("|", "\\|").replace("\n", " ")
    if sent:
        lines += ["## What was in the form when it was sent", "", "| Question | Answer | From |", "|---|---|---|"]
        lines += [f"| {md(r['q'])[:120]} | {md(r['a'])} | {r['source']} |" for r in sent]
        lines += [""]
    srcs = memory.sources(log)
    lines += ["## Filled by Job Hunter", "", "| Question | Answer | From |", "|---|---|---|"]
    for q, a in log.get("filled", []):
        lines.append(f"| {md(q)[:120]} | {md(a)} | {srcs.get(q.strip(), ('', ''))[1]} |")
    if log.get("skipped"):
        lines += ["", "## Left blank on purpose (optional)", ""] + [f"- {md(q)}" for q in log["skipped"]]
    if not sent and (log.get("todo") or log.get("unmatched")):
        lines += ["", "## Left for you", ""]
        lines += [f"- {md(q)}" for q, _ in log.get("todo", [])]
        lines += [f"- {md(q)}" for q in dict.fromkeys(log.get("unmatched", []))]
    if not sent:
        lines += ["", "_What you type in the browser is added here once the application is sent._"]
    (folder / "answers_used.md").write_text("\n".join(lines) + "\n")


def fill_page(page, answers, job_ctx, files):
    """Fill every frame of the current page and print what happened."""
    log = {"filled": [], "todo": [], "unmatched": [], "skipped": [], "resume_done": False}
    for frame in page.frames:  # Greenhouse forms often sit in an iframe
        fill_frame(frame, answers, job_ctx, files, log)
    print(f"  filled {len(log['filled'])} fields:")
    for q, a in log["filled"]:
        short = " ".join(str(a).split())
        print(f"    ✓ {q[:70]} → {short if len(short) < 70 else short[:67] + '...'}")
    if log["skipped"]:
        print("  left blank on purpose (optional): " + "; ".join(q[:40] for q in log["skipped"]))
    if log["todo"]:
        print("  needs you:")
        for q, why in log["todo"]:
            print(f"    • {q[:70]}  [{why}]")
    if log["unmatched"]:
        print("  questions with no rule (answer them, then add a rule to answers.toml):")
        for q in dict.fromkeys(log["unmatched"]):
            print(f"    ? {q[:90]}")
    if not log["filled"] and not log["todo"]:
        print("  (no form found on this page — if it's a listing or a login page, get to the form and type r)")
    return log


def main():
    answers = tomllib.loads((ROOT / "answers.toml").read_text())
    folders = [f for f in sorted(APPS.glob("*"))
               if (f / "manifest.json").exists()
               and not (f / "submitted.flag").exists() and not (f / "skipped.flag").exists()]
    if not folders:
        print("Nothing waiting. Run ./run.sh (or wait for cron) to tailor new applications.")
        path, counts = status.write()
        print("All applications: " + " · ".join(f"{v} {k.lower()}" for k, v in counts.items()) + f"\nFull summary: {path}")
        return

    session = []

    def record(j, outcome, log=None, resume=""):
        session.append({"time": datetime.now().isoformat(timespec="minutes"), "company": j.get("company", ""),
                        "title": j.get("title", ""), "url": j.get("url", ""), "outcome": outcome,
                        "filled": len(log["filled"]) if log else 0,
                        "needs_you": (len(log["todo"]) + len(set(log["unmatched"]))) if log else 0,
                        "resume": resume})

    try:
        _run(folders, answers, record)
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        finish(session)


def finish(session):
    """Session summary in the terminal + permanent log + refreshed applications summary."""
    if session:
        print("\n" + "=" * 70 + "\nThis session:")
        for r in session:
            print(f"  {r['outcome']:<14} {r['title'][:38]:<38} @ {r['company'][:20]}"
                  + (f"  ({r['filled']} fields filled)" if r["filled"] else ""))
        log_path = ROOT / "reports" / "applications_log.csv"
        log_path.parent.mkdir(exist_ok=True)
        new = not log_path.exists()
        with open(log_path, "a", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(session[0].keys()))
            if new:
                w.writeheader()
            w.writerows(session)
    path, counts = status.write()
    print("All applications: " + " · ".join(f"{v} {k.lower()}" for k, v in counts.items()))
    print(f"Full summary: {path}")


def ask_while(prompt, tick, every=4):
    """input() that calls tick() every few seconds while it waits (to read the form you're finishing)."""
    import select
    import sys
    print(prompt, end="", flush=True)
    while True:
        try:
            ready = select.select([sys.stdin], [], [], every)[0]
        except (OSError, ValueError):  # not a terminal
            return input()
        if ready:
            return sys.stdin.readline()
        tick()


def _run(folders, answers, record):
    with sync_playwright() as p:
        import auto_apply
        hidden = os.environ.get("JH_HEADLESS") == "1"
        ctx = p.chromium.launch_persistent_context(str(ROOT / "data" / "browser-profile"), headless=hidden,
                                                   **auto_apply.window(hidden))  # visible: the page follows the window
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.set_default_timeout(5000)  # a field that can't be filled fails fast instead of hanging 30 s
        if not hidden:
            auto_apply.fit_window(page)
        for n, f in enumerate(folders, 1):
            j = json.loads((f / "job.json").read_text())
            m = json.loads((f / "manifest.json").read_text())
            notes = f / "notes.md"
            print(f"\n[{n}/{len(folders)}] {j['title']} @ {j['company']}")
            if notes.exists():
                print("  " + notes.read_text().splitlines()[0])
            prev = ledger.has_applied(j.get("company"), j.get("title"), j.get("url"))
            if prev:
                print(f"  Already applied on {prev['applied_at'][:10]}. Skipping.")
                (f / "skipped.flag").write_text(f"already applied {prev['applied_at'][:10]}")
                record(j, "already applied")
                continue
            if m.get("eligibility") == "blocked":
                print(f"  ⛔ Not eligible: {m.get('eligibility_reason')}. Skipping.")
                (f / "skipped.flag").write_text("ineligible")
                record(j, "not eligible")
                continue
            fit = m.get("fit")
            if not isinstance(fit, (int, float)):
                mfit = re.match(r"\s*Fit:\s*(\d+)", notes.read_text()) if notes.exists() else None
                fit = int(mfit.group(1)) if mfit else None
            if fit is not None and fit < MIN_FIT:
                print(f"  ↓ Low fit ({fit}/10, below min_fit_to_apply = {MIN_FIT}). Skipping; "
                      "lower min_fit_to_apply in config.toml to see these.")
                (f / "skipped.flag").write_text(f"low fit {fit}/10")
                record(j, "low fit")
                continue
            if m.get("eligibility") == "check":
                print(f"  ⚠️  Eligibility to check: {m.get('eligibility_reason')}")
            if m.get("added_without_bank_evidence"):
                print("  ⚠️  Added without bank evidence (build/learn before submitting): "
                      + ", ".join(m["added_without_bank_evidence"]))
            for z in m.get("starter_project_zips") or []:
                print(f"     starter project: {f / z} — push to GitHub first")

            resume = f / (m.get("resume_pdf") or "")
            if not resume.is_file():
                print("  no resume PDF found; skipping")
                record(j, "no resume")
                continue
            import tailor
            if tailor.retire_long_resume(f):  # one page only
                print("  the resume is longer than one page: skipped; it's tailored again at one page next time")
                continue
            cover = f / m["cover_letter_pdf"] if m.get("cover_letter_pdf") else None
            cl_txt = f / (m.get("cover_letter_txt") or "cover_letter.txt")
            office, office_fb = office_choice(m, j)
            job_ctx = {"why_company": m.get("why_company", ""),
                       "cover_letter_text": cl_txt.read_text() if cl_txt.is_file() else "",
                       "preferred_office": office, "preferred_office_fallback": office_fb}
            files = {"resume": str(resume), "cover": str(cover) if cover and cover.is_file() else None}

            try:
                page.goto(j.get("apply_url") or j["url"], wait_until="domcontentloaded", timeout=45000)
                page.wait_for_timeout(3000)
            except Exception as e:
                print(f"  couldn't open the application page ({str(e).splitlines()[0]}); try later")
                record(j, "page error")
                continue
            addr_key, addr = address_for(m, j, answers)
            job_answers = {**answers, "personal": {**answers["personal"], **addr}}
            print(f"  address: {addr['street_address']}, {addr['location']} {addr['postal_code']} ({addr_key})")
            if j.get("source") in JOB_BOARDS:
                print(f"  ℹ️  This link is a {j['source']} listing. Click its Apply button to reach the company's form,\n"
                      "     then type r here to fill that page.")
            log = fill_page(page, job_answers, job_ctx, files)
            (f / "fill_log.json").write_text(json.dumps(log, indent=2, ensure_ascii=False))
            write_answers(f, j, log)
            seen = memory.keep({}, page)  # what's in the form, read again while you finish it

            while True:
                ans = ask_while("\n  Check every field, finish the rest, click Submit yourself.\n"
                                "  [y] submitted   [r] re-fill this page   [s] skip for good   [Enter] later   [q] quit > ",
                                lambda: memory.keep(seen, ctx.pages[-1])).strip().lower()
                if ans != "r":
                    break
                page = ctx.pages[-1]  # follow you to the newest tab (Apply buttons often open one)
                page.set_default_timeout(5000)
                page.bring_to_front()
                page.wait_for_timeout(1500)
                log = fill_page(page, job_answers, job_ctx, files)  # e.g. after clicking through to the real form
                (f / "fill_log.json").write_text(json.dumps(log, indent=2, ensure_ascii=False))
                write_answers(f, j, log)
            stamp = datetime.now().isoformat(timespec="minutes")
            sent = memory.write_sent(f, j, seen, log, "you") if ans == "y" else None
            write_answers(f, j, log, {"y": "submitted", "s": "skipped"}.get(ans, "not submitted yet"), sent)
            if ans == "y":
                learned = memory.learn(seen, log, j)
                if learned:
                    print(f"  learned {learned} answer(s) from you for next time (dashboard: What it learned)")
                (f / "submitted.flag").write_text(stamp)
                ledger.record(f, j, m, by="you")
                record(j, "SUBMITTED", log, resume.name)
            elif ans == "s":
                (f / "skipped.flag").write_text(stamp)
                record(j, "skipped", log)
            elif ans == "q":
                record(j, "later", log)
                break
            else:
                record(j, "later", log)
        ctx.close()


if __name__ == "__main__":
    import sys
    watch = "--watch" in sys.argv  # started from the dashboard: a visible browser that waits for you when needed
    if "--auto" in sys.argv:
        import auto_apply
        auto_apply.run(watch=watch)
    elif "--approved" in sys.argv:  # "Approve and send now" on the dashboard: the approved ones, sent now
        import approval
        import auto_apply
        folders = approval.approved()
        if folders:
            auto_apply.run(only=folders, watch=watch)
        else:
            print("Nothing approved is waiting to be sent.")
    elif "--finish" in sys.argv:  # jobs waiting for an emailed code (or the folders named after --finish)
        import auto_apply
        names = [a for a in sys.argv[sys.argv.index("--finish") + 1:] if not a.startswith("--")]
        folders = [APPS / n for n in names if (APPS / n).resolve().parent == APPS.resolve()] if names else \
                  [f for f in sorted(APPS.glob("*")) if (f / "code.flag").exists() and not (f / "submitted.flag").exists()]
        if folders:
            auto_apply.run(only=folders, watch=watch)
        else:
            print("No applications are waiting for a code.")
    else:
        main()
