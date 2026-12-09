#!/usr/bin/env python3
"""Compile a Jake's-format resume, check the page limit, and fix orphaned headings.

Usage:
    python build_resume.py path/to/resume.tex [--max-pages 1] [--outdir DIR]

What it does
1. Compiles the .tex with pdflatex (same engine Overleaf uses by default).
2. Reads every page of the PDF and looks at the last lines of each non-final page.
   If a section heading (e.g. "Projects") or an entry heading (a company or project
   title) sits there with almost no content after it, it inserts \\newpage before
   that heading IN THE .TEX FILE and recompiles, so the Overleaf code and the PDF
   stay identical.
3. Reports page count, whether the limit is respected, and how full the last page is.

Exit code 0 = within page limit and no orphans left; 1 = needs attention (see JSON).
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pdfplumber


AUTO_MARK = "\\newpage % auto-orphan-fix\n"


def strip_auto_fixes(src: str) -> str:
    return src.replace(AUTO_MARK, "")


def compile_tex(tex: Path, outdir: Path) -> Path:
    outdir.mkdir(parents=True, exist_ok=True)
    cmd = ["pdflatex", "-interaction=nonstopmode", "-halt-on-error",
           f"-output-directory={outdir}", str(tex)]
    res = subprocess.run(cmd, cwd=tex.parent, capture_output=True, text=True, timeout=180)
    pdf = outdir / (tex.stem + ".pdf")
    if res.returncode != 0 or not pdf.exists():
        log = (outdir / (tex.stem + ".log"))
        tail = log.read_text(errors="ignore")[-3000:] if log.exists() else res.stdout[-3000:]
        print(json.dumps({"status": "compile_error", "log_tail": tail}, indent=2))
        sys.exit(2)
    return pdf


def latex_to_plain(s: str) -> str:
    s = s.replace("\\&", "&").replace("\\%", "%").replace("\\#", "#").replace("\\$", "$")
    s = s.replace("\\_", "_").replace("--", "–")
    s = re.sub(r"\\[a-zA-Z]+\*?", "", s)
    s = s.replace("{", "").replace("}", "")
    return re.sub(r"\s+", " ", s).strip()


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def find_headings(tex_src: str):
    sections = re.findall(r"\\(?:resumeSection|section\*?)\{([^}]*(?:\\&[^}]*)*)\}", tex_src)
    entries = []
    for m in re.finditer(r"\\resumeSubheading\s*\{([^}]*)\}", tex_src):
        entries.append(("sub", latex_to_plain(m.group(1)), m.start()))
    for m in re.finditer(r"\\resumeProjectHeading\s*\{\s*\\textbf\{([^}]*)\}", tex_src):
        entries.append(("proj", latex_to_plain(m.group(1)), m.start()))
    # Trevor-format macros
    for m in re.finditer(r"\\entry\s*\{([^}]*)\}", tex_src):
        entries.append(("sub", latex_to_plain(m.group(1)), m.start()))
    for m in re.finditer(r"\\projectentry\s*\{([^}]*)\}", tex_src):
        entries.append(("proj", latex_to_plain(m.group(1)), m.start()))
    return [latex_to_plain(s) for s in sections], entries


def page_lines(page):
    words = sorted(page.extract_words(keep_blank_chars=False), key=lambda w: (w["top"], w["x0"]))
    groups = []
    for w in words:
        mid = (w["top"] + w["bottom"]) / 2
        if groups and abs(mid - groups[-1]["mid"]) <= 4:
            groups[-1]["words"].append(w)
        else:
            groups.append({"mid": mid, "words": [w]})
    lines = []
    for g in groups:
        ws = sorted(g["words"], key=lambda w: w["x0"])
        text = " ".join(w["text"] for w in ws)
        if text.strip() in ("•", "–", "-"):
            continue  # stray bullet glyphs are not content lines
        lines.append({"text": text, "bottom": max(w["bottom"] for w in ws)})
    return lines


def detect_orphans(pdf: Path, sections, entries):
    issues = []
    with pdfplumber.open(pdf) as doc:
        n = len(doc.pages)
        fill = None
        for i, page in enumerate(doc.pages):
            lines = page_lines(page)
            if i == n - 1:
                if lines:
                    fill = round(lines[-1]["bottom"] / page.height, 2)
                continue
            tail = lines[-4:]
            for j, ln in enumerate(tail):
                after = len(tail) - j - 1
                t = norm(ln["text"])
                for s in sections:
                    if t == norm(s) and after <= 1:
                        issues.append({"page": i + 1, "kind": "section", "title": s})
                for kind, title, _ in entries:
                    if norm(title) and t.startswith(norm(title)) and after <= 1:
                        issues.append({"page": i + 1, "kind": kind, "title": title})
        return n, fill, issues


def insert_newpage(tex_src: str, issue, sections, entries) -> str:
    def before(pos):
        return tex_src[:pos] + AUTO_MARK + tex_src[pos:]

    if issue["kind"] == "section":
        m = re.search(r"\\(?:resumeSection|section)\{" + re.escape(issue["title"]).replace("\\&", "\\\\&"), tex_src)
        if not m:
            # fall back to a loose match on the raw heading
            for mm in re.finditer(r"\\(?:resumeSection|section)\{([^}]*)\}", tex_src):
                if norm(latex_to_plain(mm.group(1))) == norm(issue["title"]):
                    m = mm
                    break
        return before(m.start()) if m else tex_src

    # entry heading: if it is the first entry of its section, move the section instead
    for kind, title, pos in entries:
        if title == issue["title"]:
            prev_sec = None
            for mm in re.finditer(r"\\(?:resumeSection|section)\{[^}]*\}", tex_src[:pos]):
                prev_sec = mm
            between = tex_src[prev_sec.end():pos] if prev_sec else ""
            first_in_section = not re.search(r"\\(resumeSubheading|resumeProjectHeading|entry|projectentry)\b", between)
            if prev_sec and first_in_section:
                return before(prev_sec.start())
            return before(pos)
    return tex_src


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tex")
    ap.add_argument("--max-pages", type=int, default=1)  # one page only (Alex, 2026-12-08)
    ap.add_argument("--outdir", default=None)
    args = ap.parse_args()

    tex = Path(args.tex).resolve()
    outdir = Path(args.outdir).resolve() if args.outdir else tex.parent / "build"
    fixes = []
    # Start every build from the author's content: drop page breaks a previous run inserted.
    clean = strip_auto_fixes(tex.read_text())
    tex.write_text(clean)
    for _ in range(4):
        src = tex.read_text()
        sections, entries = find_headings(src)
        pdf = compile_tex(tex, outdir)
        pages, fill, issues = detect_orphans(pdf, sections, entries)
        if not issues or pages > args.max_pages:
            break  # over the limit: content must be trimmed first, page breaks would not help
        new_src = insert_newpage(src, issues[0], sections, entries)
        if new_src == src:
            break
        tex.write_text(new_src)
        trial = compile_tex(tex, outdir)
        t_pages, _, _ = detect_orphans(trial, *find_headings(new_src))
        if t_pages > args.max_pages:
            tex.write_text(src)  # the fix would break the page limit; keep content and report
            pdf = compile_tex(tex, outdir)
            pages, fill, issues = detect_orphans(pdf, sections, entries)
            break
        fixes.append(issues[0])
    final_pdf = tex.with_suffix(".pdf")
    shutil.copy(pdf, final_pdf)

    ok = pages <= args.max_pages and not issues
    report = {
        "status": "ok" if ok else "needs_attention",
        "pdf": str(final_pdf),
        "pages": pages,
        "max_pages": args.max_pages,
        "within_page_limit": pages <= args.max_pages,
        "last_page_fill": fill,
        "orphan_fixes_applied": fixes,
        "remaining_orphans": issues,
    }
    if pages > args.max_pages:
        report["advice"] = ("Over the page limit: drop the least JD-relevant project or bullets, "
                            "shorten long bullets to one line, merge skills lines, then rebuild. "
                            "If a \\newpage was auto-inserted, remove it before trimming and rebuild.")
    elif fill is not None and pages > 1 and fill < 0.2:
        report["advice"] = ("Last page is under 20% full: tighten to one page, or add JD-relevant "
                            "content so the second page looks intentional.")
    print(json.dumps(report, indent=2))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
