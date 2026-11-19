"""
What the browser is doing, as pictures:

  data/live/frame.jpg + state.json   the latest view, shown in the dashboard's live browser panel
  applications/<job>/steps/          a picture at each key moment (opened, filled, submitted, error)
  applications/<job>/steps.json      captions for the replay ("See what happened" on the dashboard)
"""
import json
import os
import shutil
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LIVE = ROOT / "data" / "live"
HIGHLIGHT_JS = """e => { e.scrollIntoView({block: 'center', inline: 'nearest'});
  e.style.outline = '3px solid #f59e0b'; e.style.outlineOffset = '2px'; e.style.transition = 'outline-color .6s';
  setTimeout(() => { e.style.outline = ''; e.style.outlineOffset = ''; }, 1600); }"""


class Live:
    def __init__(self):
        LIVE.mkdir(parents=True, exist_ok=True)
        self.folder, self.steps, self.job, self.last = None, [], "", 0.0

    def _state(self, **kv):
        tmp = LIVE / "state.tmp"
        tmp.write_text(json.dumps({"t": datetime.now().isoformat(timespec="seconds"), "job": self.job, **kv}))
        os.replace(tmp, LIVE / "state.json")

    def begin_job(self, folder, job):
        self.folder = Path(folder)
        self.job = f"{job.get('title', '')} @ {job.get('company', '')}"
        self.steps = []
        shutil.rmtree(self.folder / "steps", ignore_errors=True)
        (self.folder / "steps").mkdir(parents=True, exist_ok=True)
        self._state(step="Starting", url="", active=True)

    def snap(self, page, step, keep=False, min_gap=0.7):
        """Update the live view (throttled); keep=True also saves it to this job's replay."""
        now = time.time()
        if not keep and now - self.last < min_gap:
            return
        self.last = now
        try:
            tmp = LIVE / "frame.tmp.jpg"
            page.screenshot(path=str(tmp), type="jpeg", quality=62, timeout=4000)
            os.replace(tmp, LIVE / "frame.jpg")
        except Exception:
            return
        url = ""
        try:
            url = page.url
        except Exception:
            pass
        self._state(step=step, url=url, active=True)
        if keep and self.folder:
            n = len(self.steps) + 1
            name = f"{n:02d}.jpg"
            shutil.copy(LIVE / "frame.jpg", self.folder / "steps" / name)
            self.steps.append({"n": n, "img": name, "step": step, "url": url,
                               "t": datetime.now().isoformat(timespec="seconds")})
            (self.folder / "steps.json").write_text(json.dumps(self.steps, indent=1))

    def field(self, loc, label):
        """Highlight the field just filled, then refresh the live view."""
        try:
            loc.evaluate(HIGHLIGHT_JS)
        except Exception:
            pass
        self.snap(loc.page, f"Filled {label}"[:140])

    def idle(self, msg):
        try:
            last_url = json.loads((LIVE / "state.json").read_text()).get("url", "")
        except Exception:
            last_url = ""
        self._state(step=msg, url=last_url, active=False)
