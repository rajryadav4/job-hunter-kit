"""The look shared by Job Hunter's simple pages (morning report, the phone sign-in page): Apple-style frosted glass over
a soft colour field, Apple system colours, light and dark, and the Day / Auto / Night switch. dashboard.html and
setup.html carry the same tokens in their own <style>."""

HEAD = ('<script>try{const t=localStorage.getItem("jh-theme");if(t==="light"||t==="dark")'
        'document.documentElement.dataset.theme=t}catch(e){}</script>')

_DARK = """--accent:#7d7aff;--accent-2:#5ac8f5;--ink:#f5f5f7;--mut:rgba(235,235,245,.62);--line:rgba(255,255,255,.09);
  --hair:rgba(255,255,255,.12);--glass:rgba(38,38,46,.55);--glass-strong:rgba(52,52,62,.9);--bg:rgba(118,118,128,.22);
  --ok:#30d158;--warn:#ff9f0a;--bad:#ff453a;--shadow:0 1px 1px rgba(0,0,0,.2),0 10px 36px rgba(0,0,0,.35);
  --field-a:#1b1840;--field-b:#0c2a33;--field-c:#2a1430;--field-d:#0d0e14;color-scheme:dark;"""

CSS = """:root{--accent:#5856d6;--accent-2:#30b0c7;--ink:#1d1d1f;--mut:rgba(60,60,67,.66);--line:rgba(60,60,67,.14);
  --hair:rgba(255,255,255,.72);--glass:rgba(255,255,255,.58);--glass-strong:rgba(255,255,255,.85);--bg:rgba(118,118,128,.10);
  --ok:#248a3d;--warn:#c45d00;--bad:#d70015;--shadow:0 1px 1px rgba(0,0,0,.03),0 8px 30px rgba(31,38,80,.08);
  --blur:saturate(180%) blur(28px);--field-a:#e9ecff;--field-b:#dff6f7;--field-c:#fdeef4;--field-d:#f3f4f8;color-scheme:light}
@media (prefers-color-scheme: dark){:root:not([data-theme=light]){""" + _DARK + """}}
:root[data-theme=dark]{""" + _DARK + """}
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

_SUN = ('<svg viewBox="0 0 24 24" width="15" height="15" aria-hidden="true"><circle cx="12" cy="12" r="4.2" fill="currentColor"/>'
        '<g stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M12 2.5v2.2M12 19.3v2.2M2.5 12h2.2M19.3 12h2.2M5.3 5.3l1.6 1.6'
        'M17.1 17.1l1.6 1.6M5.3 18.7l1.6-1.6M17.1 6.9l1.6-1.6"/></g></svg>')
_MOON = ('<svg viewBox="0 0 24 24" width="15" height="15" aria-hidden="true"><path fill="currentColor" d="M20.6 14.9A8.6 8.6 0 0 1 9.1 3.4'
         'a.6.6 0 0 0-.8-.7A9.6 9.6 0 1 0 21.3 15.7a.6.6 0 0 0-.7-.8z"/></svg>')
TOGGLE = ('<div class="theme" role="group" aria-label="Appearance">'
          f'<button type="button" data-theme-set="light" title="Day" aria-label="Day">{_SUN}</button>'
          '<button type="button" data-theme-set="auto" title="Follow my Mac" aria-label="Auto: follow my Mac">Auto</button>'
          f'<button type="button" data-theme-set="dark" title="Night" aria-label="Night">{_MOON}</button></div>')
JS = """<script>
function setTheme(v,save){if(v==="light"||v==="dark")document.documentElement.dataset.theme=v;else delete document.documentElement.dataset.theme;
if(save){try{v==="auto"?localStorage.removeItem("jh-theme"):localStorage.setItem("jh-theme",v)}catch(e){}}
document.querySelectorAll("[data-theme-set]").forEach(b=>b.setAttribute("aria-pressed",String(b.dataset.themeSet===(v||"auto"))))}
document.querySelectorAll("[data-theme-set]").forEach(b=>b.addEventListener("click",()=>setTheme(b.dataset.themeSet,true)));
setTheme(document.documentElement.dataset.theme||"auto");
</script>"""


def page(title, body, extra_css=""):
    """A complete page in the Job Hunter look, with the Day / Auto / Night switch."""
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>{title}</title>{HEAD}<style>{CSS}{extra_css}</style></head><body>{body}{JS}</body></html>")
