"""
Answer memory: Job Hunter learns from the applications you finish yourself.

While an application waits for you in the browser, it keeps reading the form. When you send it, every question
you answered (one Job Hunter left empty, or one you changed) is saved in data/learned_answers.json with your answer.
The next form that asks the same thing, worded the same or nearly so, gets your answer. For new questions the
closest ones you've answered go to Claude as examples. It's a nearest-neighbour match on the wording of the
question: it works from your first application, needs no training, and runs on this Mac.

What it never learns: passwords, emailed codes, file uploads, and anything naming the company it was for
("Why Amplify?", "Have you worked for Amplify before?"). Those only serve as examples for Claude.

Every application that is sent also gets answers_submitted.json: each question, the answer that was in the form,
and where it came from (your answers file, learned from you, Claude, you in the browser).
"""
import difflib
import json
import os
import re
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LEARNED = ROOT / "data" / "learned_answers.json"

NEVER_RE = re.compile(r"password|passcode|verification code|security code|one[- ]time|\bcode\b|captcha|"
                      r"social security|\bssn\b|credit card|bank account|routing number", re.I)
STOP = set("a an the of to in on for and or is are was be you your do did does have has with at by this that "
           "please any if as from will would can could we our us what which".split())
# Words that don't change what a question asks ("Link to your GitHub" = "Link to your GitHub profile").
FILLER = set("please provide enter share list type link url profile here below optional select one".split())
EXAMPLE_AT = 0.35    # how alike to be shown to Claude as an example
MAX_ANSWER = 600     # longer answers are essays written for one job: examples only


def norm_q(q):
    q = re.sub(r"[*✱]+", " ", (q or "").lower().replace("’", "'"))
    return re.sub(r"\s+", " ", re.sub(r"[^\w'+#./ -]", " ", q)).strip()


CONTRACTIONS = [("n't", " not"), ("'re", " are"), ("'ve", " have"), ("'ll", " will"), ("'m", " am"), ("'s", "")]


def _words(q):
    q = norm_q(q)
    for short, long in CONTRACTIONS:
        q = q.replace(short, long)
    return {w for w in re.findall(r"[\w+#]+", q) if w not in STOP}


def _stems(q):
    """Meaningful words, cut to 6 letters so "graduating" and "graduation" are the same word."""
    return {w[:6] for w in _words(q)} - {w[:6] for w in FILLER}


def same_question(a, b):
    """True when two questions ask the same thing: the same meaningful words (so "not", a number, "Python" vs
    "Java" or "enrolled" vs "employed" always count), only wording around them may differ."""
    sa, sb = _stems(a), _stems(b)
    return bool(sa) and sa == sb


def similarity(a, b):
    """0..1: how close two questions are, to pick examples for Claude."""
    a, b = norm_q(a), norm_q(b)
    if not a or not b:
        return 0.0
    wa, wb = _words(a), _words(b)
    jac = len(wa & wb) / max(len(wa | wb), 1)
    return max(jac, difflib.SequenceMatcher(None, a, b).ratio())


def load():
    try:
        return json.loads(LEARNED.read_text())
    except Exception:
        return []


def save(entries):
    LEARNED.parent.mkdir(exist_ok=True)
    tmp = LEARNED.with_suffix(".tmp")
    tmp.write_text(json.dumps(entries, indent=1, ensure_ascii=False))
    os.replace(tmp, LEARNED)


def forget(key):
    """Remove one learned answer (the dashboard's Forget)."""
    entries = load()
    left = [e for e in entries if e.get("key") != key]
    save(left)
    return len(left) != len(entries)


def is_specific(q, a, company):
    """An answer written for one employer: never filled in elsewhere."""
    c = norm_q(company)
    names = {c} | ({c.split()[0]} if c.split() and len(c.split()[0]) >= 4 else set())
    text = f" {norm_q(q)} {norm_q(a)} "
    return len(a) > MAX_ANSWER or any(n and len(n) >= 3 and f" {n} " in text for n in names)


def lookup(question, options=None, entries=None):
    """Your answer to a question you've answered before (asking the same thing), or None."""
    best = next((e for e in (entries if entries is not None else load())
                 if not e.get("specific") and same_question(question, e["q"])), None)  # newest first
    if not best:
        return None
    if options:  # it must be one of this form's choices
        import apply as A
        if not all(A.pick_option(part.strip(), options) for part in best["a"].split(";")):
            return None
    return best


def examples(question, k=3, entries=None):
    """The k past answers closest to this question: examples for Claude."""
    scored = sorted(((similarity(question, e["q"]), e) for e in (entries if entries is not None else load())),
                    key=lambda x: -x[0])
    return [{"question": e["q"], "applicant_answered": e["a"][:800], "for": e.get("company", "")}
            for s, e in scored[:k] if s >= EXAMPLE_AT]


# ---------------------------------------------------------------------------------------------- reading forms

def snapshot(page):
    """{question: {"a": answer, "type": ...}} for every answered field on the page (all frames)."""
    import apply as A
    out = {}
    for fr in page.frames:
        try:
            out.update(from_fields(fr.evaluate(A.SCAN_JS)))
        except Exception:
            continue
    return out


def from_fields(fields):
    """snapshot() for one frame's SCAN_JS fields (the Chrome extension sends them as they were at Submit)."""
    out, groups = {}, {}
    for f in fields:
        q = (f.get("label") or f.get("name") or "").strip()
        if not q or f["type"] in ("file", "password") or NEVER_RE.search(q):
            continue
        if f["type"] in ("radio", "checkbox", "button"):
            g = groups.setdefault(q, {"a": [], "type": f["type"], "options": []})
            g["options"].append(f.get("option", ""))
            if f.get("checked"):
                g["a"].append(f.get("option") or "checked")
            continue
        val = f.get("shown") or ("" if f["type"] == "select-one" else f.get("value", ""))
        if val.strip():
            out[q] = {"a": val.strip(), "type": f["type"], **({"options": f["options"]} if f.get("options") else {})}
    for q, g in groups.items():
        named = [a for a in g["a"] if a != "checked"]  # (Ashby) an unlabelled box ticked beside the "Yes" button
        if named or g["a"]:
            out[q] = {"a": "; ".join(named or g["a"]), "type": g["type"], "options": g["options"]}
    return out


def keep(seen, page):
    """Add what the page shows now to `seen` (a multi-page form keeps the earlier pages). Never raises."""
    try:
        now = snapshot(page)
    except Exception:
        return seen
    seen.update(now)
    return seen


def _clean(a):
    return re.sub(r"\s+\(dropdown, check it\)$", "", str(a)).strip()


def sources(log):
    """{question: (answer Job Hunter put in, where it came from)} from a fill log."""
    out = {}
    learned, claude = set(log.get("learned", [])), set(log.get("claude", []))
    for q, a in log.get("filled", []):
        src = "learned from you" if q in learned else "Claude" if q in claude else "your answers file"
        out[q.strip()] = (_clean(a), src)
    return out


def _reformatted(a, b):
    """The same number written the form's way: "5555550142" -> "(555) 555-0142" or "+1 555-555-0142"."""
    da, db = re.sub(r"\D", "", str(a)), re.sub(r"\D", "", str(b))
    if len(da) < 4 or re.sub(r"[\d\W_]", "", str(a).lower()) != re.sub(r"[\d\W_]", "", str(b).lower()):
        return False
    return da == db or (min(len(da), len(db)) >= 10 and da[-10:] == db[-10:])


def _same(a, b):
    if _reformatted(a, b):
        return True
    import apply as A  # (apply imports this module)
    da, db = A.date_parts(str(a)), A.date_parts(str(b))
    if da and db and da == db:  # "May 27, 2027" written the form's way: "05/27/2027", "2027-05-27"
        return True
    a, b = norm_q(a), norm_q(b)
    return bool(a and b) and (a == b or a.startswith(b) or b.startswith(a))


def _by_helper(a, log):
    return any(_same(a, t) for t in log.get("helper", []) if t)


def as_sent(seen, log):
    """[{q, a, source}] for what was in the form when it was sent."""
    ours = sources(log or {})
    rows = []
    for q, v in seen.items():
        put = ours.get(q)
        if put and (_same(put[0], v["a"]) or put[0].endswith((".pdf", ".docx"))):
            src = put[1]
        elif _by_helper(v["a"], log or {}):
            src = "Claude helper"
        else:
            src = "you (in the browser)" if put is None else "you changed it in the browser"
        rows.append({"q": q, "a": v["a"], "source": src})
    for q, (a, src) in ours.items():  # filled by Job Hunter but not read back (uploads, pages it left)
        if q not in seen:
            rows.append({"q": q, "a": a, "source": src})
    return rows


def learn(seen, log, job, by_you=True):
    """Save the answers you gave yourself. Returns how many were new or changed."""
    if not seen or not by_you:
        return 0
    ours = sources(log or {})
    company = job.get("company", "")
    entries = load()
    index = {e["key"]: e for e in entries}
    n = 0
    for q, v in seen.items():
        a = v["a"]
        put = ours.get(q)
        if put and _same(put[0], a) or _by_helper(a, log or {}):  # Job Hunter's answer, kept: nothing new
            continue
        if NEVER_RE.search(q) or len(norm_q(q)) < 3 or not a.strip():
            continue
        key = norm_q(q)
        e = index.get(key)
        if e and e["a"] == a:
            continue
        index[key] = {"key": key, "q": q, "a": a, "type": v.get("type", ""), "options": v.get("options", [])[:40],
                      "company": company, "title": job.get("title", ""),
                      "at": datetime.now().isoformat(timespec="minutes"),
                      "specific": is_specific(q, a, company), "corrected": bool(put)}
        n += 1
    if n:
        save(sorted(index.values(), key=lambda e: e["at"], reverse=True))
    return n


def write_sent(folder, job, seen, log, by):
    """answers_submitted.json in the job folder: the permanent copy of what was sent."""
    rows = as_sent(seen or {}, log or {})
    (folder / "answers_submitted.json").write_text(json.dumps(
        {"job": f"{job.get('title', '')} @ {job.get('company', '')}", "url": job.get("url", ""),
         "sent_at": datetime.now().isoformat(timespec="minutes"), "sent_by": by, "answers": rows},
        indent=1, ensure_ascii=False))
    return rows


# ------------------------------------------------------------------------------------- teaching from a pasted page

# "...?", "...?*", "...? (If Yes, Please List)*": Workday marks required questions with *
QUESTION_RE = re.compile(r"\?(\s*\([^)]*\))?\s*[*✱]?\s*$|\?.*[*✱]\s*$")
NO_ANSWER_RE = re.compile(r"^(no response|not answered|-+|n/?a)$", re.I)


def from_text(text):
    """[(question, answer)] from the text of an application's review page (Workday "Review", a confirmation email...):
    a line ending in "?" and the line after it. A question with instructions under it ends at the line marked * (the
    required mark), and the answer is the line after that."""
    lines = [l.strip() for l in (text or "").splitlines() if l.strip()]
    pairs, i = [], 0
    while i < len(lines) - 1:
        if not (QUESTION_RE.search(lines[i]) and len(lines[i]) < 400):
            i += 1
            continue
        end = i
        if not re.search(r"[*✱]\s*$", lines[i]):  # instructions under the question, up to the starred line
            for k in range(i + 1, min(i + 6, len(lines) - 1)):
                if QUESTION_RE.search(lines[k]):  # the next question: this one had no instructions
                    break
                if re.search(r"[*✱]\s*$", lines[k]):
                    end = k
                    break
        q, a = lines[i], lines[end + 1]
        if not QUESTION_RE.search(a) and not NO_ANSWER_RE.match(a):
            pairs.append((re.sub(r"\s*[*✱]\s*$", "", q).strip(), a))
        i = end + 1
    return pairs


def _agrees(a, b):
    """Your answer on a form and your answers file say the same thing ("Yes" / "Yes, I am authorized...",
    "Masters" / "Master of Science", "Computer Science" / "Master of Science in Computer Science")."""
    import apply as A
    x, y = A.norm(a), A.norm(b)
    if _same(a, b) or (x and y and (x in y or y in x)):
        return True
    lx, ly = A.degree_level(x), A.degree_level(y)
    if lx and lx == ly:
        return True
    px, py = A.date_parts(a), A.date_parts(b)
    return bool(px and py and px[:2] == py[:2])  # "05/22/2028" and "May 2028"


def teach(text, company="", title="", answers=None):
    """Learn your answers from a pasted application. Questions your answers file already answers aren't learned
    (it comes first); when you answered them differently, they're returned as conflicts for you to settle.
    Returns (learned, conflicts [{"q", "here": your answer here, "file": your answers file's, "key": "misc.how_did_you_hear"
    or "" when it's a fixed text}], kept [(question, answer)])."""
    import apply as A
    answers = answers if answers is not None else __import__("tomllib").loads((ROOT / "answers.toml").read_text())
    seen, conflicts, kept = {}, [], []
    for q, a in from_text(text):
        if NEVER_RE.search(q):
            continue
        rule, ans, fallback = A.answer_for(q, answers, {})
        if rule is not None and ans and not str(ans).upper().startswith("TODO"):
            if A.is_skip(ans or "") or any(_agrees(x, a) for x in (ans, fallback) if x):
                kept.append((q, a))
            else:
                conflicts.append({"q": q, "here": a, "file": ans, "key": rule.get("answer", "")})
            continue
        seen[q] = {"a": a, "type": "text"}
    n = learn(seen, {}, {"company": company, "title": title})
    return n, conflicts, kept


def set_answer(key, value, path=None):
    """Change one answer in answers.toml ("misc.how_did_you_hear" = "Job Fair"), keeping its comments and layout.
    Only an answer that's already there can be changed; the file must still read afterwards."""
    import tomllib
    path = path or ROOT / "answers.toml"
    sect, _, name = key.partition(".")
    if not sect or not name or not re.fullmatch(r"[a-z0-9_.]+", key):
        raise ValueError("not an answer in your answers file")
    text = path.read_text()
    if name not in (tomllib.loads(text).get(sect) or {}):
        raise ValueError(f"{key} isn't in your answers file")
    lines, cur = text.splitlines(keepends=True), None
    for i, line in enumerate(lines):
        m = re.match(r"\s*\[([^\]]+)\]\s*$", line)
        if m:
            cur = m.group(1).strip()
            continue
        if cur == sect and re.match(rf"\s*{re.escape(name)}\s*=", line):
            comment = re.search(r'\s+#[^"]*$', line.rstrip("\n"))
            lines[i] = f"{name} = {json.dumps(str(value)[:500], ensure_ascii=False)}" + (comment.group(0) if comment else "") + "\n"
            new = "".join(lines)
            tomllib.loads(new)  # still a readable answers file
            path.write_text(new)
            return
    raise ValueError(f"{key} isn't in your answers file")


if __name__ == "__main__":
    import sys
    args = sys.argv[1:]
    if "--teach" not in args:
        print("python memory.py --teach <file with a pasted application> [--company NAME] [--title TITLE]")
        sys.exit(1)
    opt = lambda k: args[args.index(k) + 1] if k in args else ""
    n, conflicts, kept = teach(Path(opt("--teach")).read_text(), opt("--company"), opt("--title"))
    print(f"Learned {n} answer(s).")
    if kept:
        print(f"{len(kept)} already match your answers file.")
    for c in conflicts:
        print(f"  Different from your answers file: {c['q']}\n     here: {c['here']}\n     answers.toml: {c['file']}")
