#!/usr/bin/env python3
"""
The Excel tracker: every application sent (data/applied.json), one row each, with follow-up dates.

    python tracker.py            write reports/Job_Hunter_Tracker.xlsx (also kept up to date after each run)
    python tracker.py --open     ...and open it

Sheet "Applications": # | Company | Role | Job link | Location | Source | Date applied | Resume used | Format | Fit |
Score | ATS | Cover letter | Status | Response date | Days since applied | Next step | Follow-up date | Sent by | Notes |
Folder. Header frozen, filters on, a Status dropdown (from the "Lists" sheet), colours by status, follow-ups that are
due in amber. The file is written from the ledger each time: change responses on the dashboard (Response column), not
in the file, or they are overwritten next time.
"""
import sys
from datetime import datetime
from pathlib import Path

import ledger

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "reports" / "Job_Hunter_Tracker.xlsx"
STATUSES = ["Applied", "Check", "Interview", "Offer", "Rejected", "No reply", "Withdrawn"]
COLUMNS = [  # (header, width)
    ("#", 5), ("Company", 22), ("Role", 38), ("Job link", 30), ("Location", 20), ("Source", 16), ("Date applied", 13),
    ("Resume used", 34), ("Format", 10), ("Fit (/10)", 9), ("Score (/100)", 11), ("ATS %", 8), ("Cover letter", 11),
    ("Status", 11), ("Response date", 13), ("Days since applied", 12), ("Next step", 34), ("Follow-up date", 13),
    ("Sent by", 9), ("Notes", 36), ("Folder", 30)]
COLORS = {"Interview": "C6EFCE", "Offer": "A9D08E", "Rejected": "F4CCCC", "No reply": "E7E6E6", "Check": "FFE699",
          "Withdrawn": "D9D9D9"}


def available():
    try:
        import openpyxl  # noqa: F401
        return True
    except ImportError:
        return False


def status_of(e):
    r = e.get("response")
    if r:
        return ledger.RESPONSES.get(r, r)
    return "Check" if e.get("confirmed") is False else "Applied"


def _day(s):
    try:
        return datetime.fromisoformat(s).date()
    except Exception:
        return None


def rows(entries=None):
    """The tracker's rows, newest application first (plain Python values, also used by the tests)."""
    entries = sorted(entries if entries is not None else ledger.load(), key=lambda e: e.get("applied_at", ""), reverse=True)
    out = []
    for e in entries:
        st = status_of(e)
        fu = ledger.follow_up(e)
        out.append({
            "Company": e.get("company", ""), "Role": e.get("title", ""), "Job link": e.get("url", ""),
            "Location": e.get("location", ""), "Source": e.get("source", ""), "Date applied": _day(e.get("applied_at")),
            "Resume used": (e.get("resume") or "").split("/")[-1], "Format": e.get("format", ""), "Fit (/10)": e.get("fit"),
            "Score (/100)": e.get("score"), "ATS %": e.get("ats_after"), "Cover letter": "Y" if e.get("cover_letter") else "N",
            "Status": st, "Response date": _day(e.get("response_at")),
            "Next step": "" if e.get("response") else e.get("next_step") or ledger.NEXT_STEP,
            "Follow-up date": _day(fu) if fu else None, "Sent by": "Job Hunter" if e.get("by") == "auto" else "you",
            "Notes": e.get("note", ""), "Folder": f"applications/{e['folder']}" if e.get("folder") else ""})
    return out


def build(path=OUT, entries=None):
    """Write the .xlsx. Returns its path, or None when openpyxl isn't installed."""
    if not available():
        return None
    from openpyxl import Workbook
    from openpyxl.formatting.rule import CellIsRule, FormulaRule
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    data = rows(entries)
    wb = Workbook()
    ws = wb.active
    ws.title = "Applications"
    ws.append([h for h, _ in COLUMNS])
    col = {h: get_column_letter(i + 1) for i, (h, _) in enumerate(COLUMNS)}
    for i, r in enumerate(data, start=2):
        ws.append([None] + [r.get(h) for h, _ in COLUMNS[1:]])
        ws[f"A{i}"] = f"=ROW()-1"
        ws[f"{col['Days since applied']}{i}"] = (f'=IF({col["Date applied"]}{i}="","",TODAY()-{col["Date applied"]}{i})')
        link = r["Job link"]
        if link.startswith("http"):
            ws[f"{col['Job link']}{i}"].hyperlink = link
            ws[f"{col['Job link']}{i}"].style = "Hyperlink"
        for h in ("Date applied", "Response date", "Follow-up date"):
            ws[f"{col[h]}{i}"].number_format = "yyyy-mm-dd"
    for i, (h, w) in enumerate(COLUMNS, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="305496")
        c.alignment = Alignment(vertical="center", wrap_text=True)
    ws.freeze_panes = "A2"
    last = max(2, len(data) + 1)
    ws.auto_filter.ref = f"A1:{get_column_letter(len(COLUMNS))}{last}"

    lists = wb.create_sheet("Lists")
    lists.append(["Status"])
    for s in STATUSES:
        lists.append([s])
    dv = DataValidation(type="list", formula1=f"=Lists!$A$2:$A${len(STATUSES) + 1}", allow_blank=True)
    ws.add_data_validation(dv)
    dv.add(f"{col['Status']}2:{col['Status']}{max(last, 500)}")
    rng = f"{col['Status']}2:{col['Status']}{max(last, 500)}"
    for s, color in COLORS.items():
        ws.conditional_formatting.add(rng, CellIsRule(operator="equal", formula=[f'"{s}"'], fill=PatternFill("solid", fgColor=color)))
    fu = f"{col['Follow-up date']}2:{col['Follow-up date']}{max(last, 500)}"
    ws.conditional_formatting.add(fu, FormulaRule(formula=[f'AND({col["Follow-up date"]}2<>"",{col["Follow-up date"]}2<=TODAY())'],
                                                  fill=PatternFill("solid", fgColor="FFC000")))
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp.xlsx")
    wb.save(tmp)
    tmp.replace(path)
    return path


def update():
    """Rewrite the tracker after a run, if it's turned on ([tracker] excel) and openpyxl is installed. Never raises."""
    try:
        import tomllib
        if not tomllib.loads((ROOT / "config.toml").read_text()).get("tracker", {}).get("excel", True):
            return None
        return build()
    except PermissionError:  # open in Excel on Windows: try again next time
        return None
    except Exception:
        return None


if __name__ == "__main__":
    p = build()
    if not p:
        sys.exit("openpyxl isn't installed: run  .venv/bin/pip install -r requirements.txt")
    print(f"wrote {p.relative_to(ROOT)} ({len(ledger.load())} applications, {len(ledger.follow_ups_due())} follow-ups due today)")
    if "--open" in sys.argv:
        import platforms
        platforms.open_path(p)
