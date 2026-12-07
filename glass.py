"""The look shared by Job Hunter's simple pages (morning report, the phone sign-in page): frosted glass over a plain light
field, black, white and grays only, day only (no dark mode, no theme switch). setup.html carries the same tokens in
its own <style>."""

HEAD = ""  # no saved theme to restore: the page is always the light one

CSS = """:root{--accent:#111111;--accent-2:#555555;--ink:#1d1d1d;--mut:rgba(60,60,60,.66);--line:rgba(60,60,60,.14);
  --hair:rgba(255,255,255,.72);--glass:rgba(255,255,255,.58);--glass-strong:rgba(255,255,255,.85);--bg:rgba(118,118,118,.10);
  --ok:#111111;--warn:#3a3a3a;--bad:#000000;--shadow:0 1px 1px rgba(0,0,0,.03),0 8px 30px rgba(0,0,0,.06);
  --blur:saturate(180%) blur(28px);--field-a:#ffffff;--field-b:#ffffff;--field-c:#ffffff;--field-d:#f5f5f5;color-scheme:light}
@media (prefers-reduced-transparency: reduce){:root{--glass:var(--glass-strong);--blur:none}}
*{box-sizing:border-box}
html{background:var(--field-d)}
body{margin:0;color:var(--ink);min-height:100vh;-webkit-font-smoothing:antialiased;
  font:16px/1.55 -apple-system,BlinkMacSystemFont,"SF Pro Text","Segoe UI Variable","Segoe UI",system-ui,sans-serif;
  background:radial-gradient(60vw 50vh at 8% -5%,var(--field-a),transparent 70%),radial-gradient(50vw 45vh at 100% 8%,var(--field-b),transparent 70%),
    radial-gradient(55vw 55vh at 70% 105%,var(--field-c),transparent 70%),var(--field-d);background-attachment:fixed}
a{color:var(--accent)}
h1,h2{font-family:-apple-system,BlinkMacSystemFont,"SF Pro Display",system-ui,sans-serif;letter-spacing:-.018em}
.card,.theme{background:var(--glass);-webkit-backdrop-filter:var(--blur);backdrop-filter:var(--blur);border:1px solid var(--hair);
  box-shadow:var(--shadow),inset 0 1px 0 var(--hair)}
.card{border-radius:24px;padding:22px 24px;margin:0 0 18px}
.top{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}
.theme{display:inline-flex;gap:2px;padding:3px;border-radius:999px}
.theme button{border:0;background:transparent;color:var(--mut);height:28px;min-width:30px;padding:0 9px;border-radius:999px;font:inherit;
  font-size:12.5px;font-weight:500;display:inline-flex;align-items:center;justify-content:center;cursor:pointer}
.theme button[aria-pressed=true]{background:var(--glass-strong);color:var(--ink);box-shadow:0 1px 3px rgba(0,0,0,.1),inset 0 1px 0 var(--hair)}
"""

TOGGLE = ""  # the Day / Night switch is gone: Job Hunter is day only
JS = ""


def page(title, body, extra_css=""):
    """A complete page in the Job Hunter look (black and white, day only)."""
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>{title}</title>{HEAD}<style>{CSS}{extra_css}</style></head><body>{body}{JS}</body></html>")
