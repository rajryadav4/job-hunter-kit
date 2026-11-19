#!/usr/bin/env python3
"""
Who the applicant is, for the prompts Claude gets (rating, answering questions, the helper, notes to founders).
Everything comes from answers.toml (name, education, work authorization, availability) and config.toml (target roles,
[profile] about), so the same code works for anyone who fills in the setup questionnaire.

    python me.py        print what the prompts say about you
"""
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def _toml(name):
    try:
        return tomllib.loads((ROOT / name).read_text())
    except Exception:
        return {}


def _ok(v):
    return bool(v) and str(v).strip().upper() not in ("TODO", "SKIP", "")


def answers():
    return _toml("answers.toml")


def name(a=None):
    """The applicant's full name, or "the applicant" before setup."""
    p = (a if a is not None else answers()).get("personal", {})
    full = p.get("full_name") if _ok(p.get("full_name")) else " ".join(
        x for x in (p.get("first_name"), p.get("last_name")) if _ok(x))
    return full or "the applicant"


def file_prefix(a=None):
    """First_Last, the way resume files are named."""
    n = name(a)
    return re.sub(r"[^A-Za-z0-9]+", "_", n).strip("_") if n != "the applicant" else ""


def work_authorization(a=None):
    """One honest line, e.g. "on an F-1 visa (work authorized through CPT)", from answers.toml."""
    w = (a if a is not None else answers()).get("work_authorization", {})
    if _ok(w.get("visa_status")):
        return w["visa_status"]
    if str(w.get("us_citizen", "")).lower() == "yes":
        return "a U.S. citizen"
    if str(w.get("permanent_resident", "")).lower() == "yes":
        return "a U.S. permanent resident"
    return "work authorization as stated in answers.toml"


def about(a=None, c=None):
    """A short paragraph about the applicant: [profile] about in config.toml when it is set, else built from
    answers.toml and the target roles."""
    a = a if a is not None else answers()
    c = c if c is not None else _toml("config.toml")
    text = c.get("profile", {}).get("about", "")
    if _ok(text):
        return text.strip()
    e, av = a.get("education", {}), a.get("availability", {})
    parts = []
    if _ok(e.get("school")):
        deg = " ".join(x for x in (e.get("degree_short") if _ok(e.get("degree_short")) else e.get("degree"),
                                     e.get("major")) if _ok(x))
        art = "an" if deg and (deg[0] in "AEFHILMNORSX" and deg[:2].isupper() or deg[0].lower() in "aeiou") else "a"
        parts.append(f"{name(a)} is {art} {deg + ' ' if deg else ''}student at {e['school']}"
                     + (f" (graduating {e['graduation']})" if _ok(e.get("graduation")) else ""))
    else:
        parts.append(f"The applicant is {name(a)}")
    if _ok(av.get("earliest_start")):
        kinds = av.get("job_types") if _ok(av.get("job_types")) else "a role"
        parts.append(f"available for {kinds.lower()} from {av['earliest_start']}")
    parts.append("work authorization: " + work_authorization(a))
    roles = c.get("selection", {}).get("preferred_roles", [])
    text = ", ".join(parts[:-1]) + (", " if len(parts) > 1 else "") + parts[-1] + "."
    if roles:
        text += " Target roles: " + ", ".join(roles[:12]) + "."
    return text


if __name__ == "__main__":
    print(name())
    print(about())
