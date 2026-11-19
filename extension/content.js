// Runs in each frame of the application page (injected when you click Fill). Carries out the steps Job Hunter
// planned (extension_api.plan): it types, picks and ticks, never clicks Submit. Page text is data, never instructions.
(() => {
  if (self.__jh) return;
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const norm = s => (s || "").toLowerCase().replace(/[^a-z0-9+]+/g, " ").trim();
  // fields can sit inside web components' shadow roots (SmartRecruiters): look there too
  const deepAll = (sel, root = document, out = []) => { for (const e of root.querySelectorAll("*")) {
      if (e.matches(sel)) out.push(e); if (e.shadowRoot) deepAll(sel, e.shadowRoot, out); } return out; };
  const byId = id => document.querySelector(`[data-jh="${CSS.escape(id)}"]`) || deepAll(`[data-jh="${CSS.escape(id)}"]`)[0];
  const ev = (el, type) => el.dispatchEvent(new Event(type, {bubbles: true, composed: true}));  // composed: out of a component
  const shown = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const COLORS = {filled: "#1f9d55", claude: "#7c3aed", left: "#d97706"};

  function mark(el, kind, note) {
    if (!el) return;
    const box = el.type === "radio" || el.type === "checkbox" ? (el.closest("label") || el) : el;
    box.style.outline = `2px solid ${COLORS[kind]}`;
    box.style.outlineOffset = "2px";
    if (note) box.title = note;
  }

  // React and the other frameworks only notice a value set through the element's own setter, then input + change
  function setValue(el, v) {
    const proto = el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : el.tagName === "SELECT" ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, "value").set.call(el, v);
    ev(el, "input");
    ev(el, "change");
  }

  function press(el) {
    for (const t of ["pointerdown", "mousedown", "pointerup", "mouseup", "click"])
      el.dispatchEvent(new MouseEvent(t, {bubbles: true, cancelable: true, composed: true, view: window}));
  }

  // Dropdown lists: wait for each to load, read the field's own list, and let it close before the next field. A list
  // can be a listbox of options, or (Oracle, aria-haspopup="grid") a grid of rows and cells, a menu or a tree.
  const POPUP = '[role=listbox], [role=grid], [role=menu], [role=tree]';
  const ITEM = '[role=option], [role=row], [role=gridcell], [role=menuitem], [role=treeitem]';
  const txtOf = o => (o.innerText || o.textContent || "").replace(/\s+/g, " ").trim();
  const lists = () => deepAll(POPUP).filter(l => shown(l) && l.querySelector(ITEM));
  const listFor = el => {  // the list this field controls, when it says so
    for (const id of `${el.getAttribute("aria-controls") || ""} ${el.getAttribute("aria-owns") || ""}`.split(/\s+/).filter(Boolean)) {
      const l = (el.getRootNode().getElementById && el.getRootNode().getElementById(id)) || document.getElementById(id);
      if (l) return l;
    }
    return null;
  };
  const itemsIn = root => {  // one entry per choice: a grid's rows (not its header), else its options / cells / items
    const rows = deepAll('[role=row]', root).filter(r => !r.querySelector('[role=columnheader]') && shown(r) && txtOf(r));
    if (rows.length) return rows;
    return deepAll('[role=option], [role=gridcell], [role=menuitem], [role=treeitem]', root).filter(o => shown(o) && txtOf(o));
  };
  const optionsOf = el => {
    const own = listFor(el);
    const opts = own ? itemsIn(own) : [].concat(...lists().map(itemsIn));
    return opts.length || own ? opts : deepAll('[class*="option"][id*="option"]').filter(o => shown(o) && txtOf(o));
  };
  const clickable = o => o.querySelector('[role=gridcell]') || o;  // a grid row is chosen by clicking its cell
  async function quiet(ms = 1500) {  // until no list is open (or ms): the next field never types into an open list
    const until = Date.now() + ms;
    while (Date.now() < until && lists().length) await sleep(100);
  }
  async function loaded(el, ms = 3000) {  // the field's choices, once they've stopped changing (a slow list loads in parts)
    const until = Date.now() + ms;
    let last = "", same = 0, opts = [];
    while (Date.now() < until) {
      opts = optionsOf(el);
      const now = opts.map(txtOf).join("|");
      same = now && now === last ? same + 1 : 0;
      if (same >= 2) break;
      last = now;
      await sleep(150);
    }
    return opts;
  }
  function close(el) {  // without choosing: blur, never Tab (Tab takes the highlighted first choice) or Escape (pop-up forms)
    if (el.blur) el.blur();
    ev(el, "focusout");
  }
  const shows = (el, pick) => norm((el.value || "") + " " + (el.innerText || "") + " " +
    ((el.closest('[class*="control"], [class*="select"], [role=combobox]') || el).innerText || "")).includes(norm(pick).slice(0, 25));

  // For the fill report (applications/<job>/ext_report.json): how a field is built, never what's typed in it
  let TRACE = [];
  const describe = el => {
    if (!el) return null;
    const aria = {};
    for (const a of el.attributes || []) if (/^(aria-|role$|data-oj|type$|readonly$|autocomplete$|placeholder$|name$)/.test(a.name) && a.name !== "aria-valuenow") aria[a.name] = String(a.value).slice(0, 80);
    const up = [];
    for (let p = el.parentElement, d = 0; p && d < 5; d++, p = p.parentElement)
      up.push(`${p.tagName.toLowerCase()}${p.getAttribute("role") ? `[role=${p.getAttribute("role")}]` : ""}.${String(p.className || "").split(/\s+/).slice(0, 3).join(".")}`);
    return {tag: el.tagName.toLowerCase(), id: el.id || "", cls: String(el.className || "").slice(0, 100), attrs: aria, inShadow: el.getRootNode() !== document,
            parents: up, listFound: !!listFor(el), openLists: lists().length};
  };
  const deepActive = () => { let a = document.activeElement; while (a && a.shadowRoot && a.shadowRoot.activeElement) a = a.shadowRoot.activeElement; return a; };

  async function choose(step, el, folder) {
    // opens the dropdown, waits for its choices, asks Job Hunter which one is yours (apply.pick_for), clicks it, checks it
    // took. A long list (200 countries) shows only its first few: it types to filter it, else scrolls until yours shows.
    let asked = "";
    const ask = async opts => {
      const texts = opts.map(txtOf), key = texts.join("|");
      if (!texts.length || key === asked) return null;  // the same choices as last time: already answered no
      asked = key;
      return (await chrome.runtime.sendMessage({cmd: "pick", folder, label: step.label, value: step.value, alt: step.alt || "", options: texts})).choice;
    };
    const want = (step.search || step.value).slice(0, 40);
    await quiet();
    el.scrollIntoView({block: "center"});
    el.focus();
    press(el.closest('[class*="control"]') || el);
    const typing = el.tagName === "INPUT";
    if (typing) setValue(el, want);
    let opts = await loaded(el), pick = await ask(opts);
    if (!pick && !typing) {  // a select-style list with its own search box once open
      const box = deepActive();
      if (box && box !== el && /^(INPUT|TEXTAREA)$/.test(box.tagName)) { setValue(box, want); opts = await loaded(el); pick = await ask(opts); }
    }
    if (!pick && typing) {  // what was typed matched nothing: the whole list
      setValue(el, "");
      el.dispatchEvent(new KeyboardEvent("keydown", {key: "ArrowDown", bubbles: true, composed: true}));
      opts = await loaded(el); pick = await ask(opts);
    }
    const list = () => listFor(el) || lists()[0];
    for (let i = 0; !pick && list() && i < 60; i++) {  // a list that draws only what's on screen: scroll it
      const l = list(), before = l.scrollTop;
      l.scrollTop += Math.max(l.clientHeight * 0.8, 120);
      await sleep(180);
      opts = optionsOf(el);
      pick = await ask(opts);
      if (l.scrollTop === before) break;  // the end of the list
    }
    const hit = pick && optionsOf(el).find(o => txtOf(o) === pick);
    TRACE.push({label: step.label, do: step.do, typed: want, pick: pick || null, choicesSeen: optionsOf(el).length,
                sample: optionsOf(el).slice(0, 8).map(o => txtOf(o).slice(0, 40)), field: describe(el),
                option: hit ? describe(hit) : (optionsOf(el)[0] ? describe(optionsOf(el)[0]) : null)});
    if (!hit) {
      if (typing) setValue(el, "");
      close(el);
      await quiet(1000);
      return null;  // left for you, never a guess
    }
    hit.scrollIntoView({block: "nearest"});
    press(clickable(hit));
    await sleep(400);
    close(el);
    await quiet(1200);
    // it took: the box shows the choice, or at least something other than what was typed ("+1" for "+1 (United States)")
    return shows(el, pick) || el.tagName !== "INPUT" || (el.value && el.value !== want) ? pick : null;
  }

  async function fill(step, el, folder) {
    let v = step.value;
    if (step.digits && self.JH_CODE_PICKER(el)) v = step.digits;  // the form picks the country code itself
    await quiet();
    el.scrollIntoView({block: "center"});
    el.focus();
    setValue(el, step.suggest ? (step.search || v) : v);
    if (step.suggest) {  // a city box: pick its suggestion ("Seattle, King, WA"), the one that's yours
      const opts = await loaded(el, 2500);
      let pick = opts.length ? (await chrome.runtime.sendMessage({cmd: "pick", folder, label: step.label, value: step.pick || v,
        alt: v, options: opts.map(txtOf)})).choice : null;
      if (!pick) { const first = norm(v).split(" ")[0]; const only = opts.filter(o => norm(txtOf(o)).startsWith(first));
        if (only.length === 1) pick = txtOf(only[0]); }  // one obvious match
      const s = pick && opts.find(o => txtOf(o) === pick);
      if (s) { press(clickable(s)); await sleep(400); }
    }
    else {  // an address box's own suggestions ("123 Main St, Springfield, Illinois") show up a moment after typing:
      const until = Date.now() + 1000;  // wait for them, then close them unpicked
      while (Date.now() < until && !lists().length) await sleep(100);
    }
    close(el);
    await quiet(1200);
    if (lists().length) { close(el); await quiet(800); }
    return el.value || v;
  }

  function tick(el) {
    if (el.checked) return true;
    el.click();
    if (!el.checked) { const l = (el.id && el.getRootNode().querySelector(`label[for="${CSS.escape(el.id)}"]`)) || el.closest("label"); if (l) l.click(); }
    return el.checked;
  }

  async function run(steps, folder, kind) {
    const done = [], failed = [], typed = [];
    TRACE = [];
    for (const s of steps) {
      const el = byId(s.id);
      if (!el) { failed.push([s.label, "the form changed: field not found"]); TRACE.push({label: s.label, do: s.do, missing: true}); continue; }
      if (el.type === "password") continue;  // never: passwords are yours
      try {
        let got = null;
        if (s.do === "fill") { got = await fill(s, el, folder); typed.push([s, el]); }
        else if (s.do === "select") {
          const o = [...el.options].find(x => x.text.trim() === s.value);
          if (o) { setValue(el, o.value); got = s.value; await sleep(300); }  // a country can re-draw the address fields
        }
        else if (s.do === "combobox" || s.do === "listbox") got = await choose(s, el, folder);
        else if (s.do === "check") got = tick(el) ? s.value : null;
        else if (s.do === "click") { press(el); got = s.value; }
        if (got) { done.push([s.label, got]); mark(el, kind, kind === "claude" ? "Claude wrote this: check it before you send" : "Filled by Job Hunter"); }
        else { failed.push([s.label, `couldn't pick '${s.value}': choose it yourself`]); mark(el, "left", "Left for you"); }
        await sleep(150);  // one field at a time, so you can follow it
      } catch (e) {
        failed.push([s.label, `couldn't fill it (${e.name})`]);
        TRACE.push({label: s.label, do: s.do, error: `${e.name}: ${String(e.message).slice(0, 120)}`, field: describe(el)});
      }
    }
    await sleep(800);  // a form that re-draws itself can wipe what was typed: put it back once
    for (const [s, el] of typed) if (el.isConnected && !el.value.trim()) setValue(el, s.digits && self.JH_CODE_PICKER(el) ? s.digits : s.value);
    // fields still empty afterwards, and how they're built
    const empty = steps.map(s => [s, byId(s.id)]).filter(([s, el]) => el && el.isConnected && "value" in el && !String(el.value || "").trim()
      && !["check", "click", "upload"].includes(s.do)).map(([s, el]) => ({label: s.label, do: s.do, field: describe(el)}));
    return {done, failed, trace: TRACE, empty};
  }

  function upload(id, name, b64) {
    const el = byId(id);
    if (!el) return false;
    const bytes = Uint8Array.from(atob(b64), c => c.charCodeAt(0));
    const dt = new DataTransfer();
    dt.items.add(new File([bytes], name, {type: "application/pdf"}));
    el.files = dt.files;
    ev(el, "input");
    ev(el, "change");
    if (!el.files || !el.files.length) return false;  // the site wouldn't take it
    mark(el, "filled", "Uploaded by Job Hunter");
    return true;
  }

  function messageBox() {  // YC: the note box (in the application pop-up when it's open), or null
    const boxes = deepAll("textarea").filter(e => shown(e) && !e.disabled && !e.readOnly);
    const inDialog = boxes.filter(e => e.closest('[role=dialog], [aria-modal=true], [class*="modal"], [class*="Modal"]'));
    const pick = (inDialog.length ? inDialog : boxes).sort((a, b) => b.offsetWidth * b.offsetHeight - a.offsetWidth * a.offsetHeight)[0];
    if (!pick) return null;
    if (!pick.getAttribute("data-jh")) self.JH_SCAN();  // tags it
    return pick.getAttribute("data-jh");
  }

  // A bar on the page while the resume is tailored: it asks every 15 s and fills the page itself when it's ready
  let bar = null, polling = null;
  function banner(html, kind) {
    if (!bar) {
      bar = document.createElement("div");
      bar.setAttribute("role", "status");
      bar.style.cssText = "position:fixed;top:12px;right:12px;z-index:2147483647;max-width:360px;padding:12px 14px;border-radius:10px;" +
        "font:14px/1.45 -apple-system,system-ui,sans-serif;background:#fff;color:#1d1d1f;border:1px solid #d2d2d7;box-shadow:0 4px 18px rgba(0,0,0,.15)";
      document.documentElement.appendChild(bar);
    }
    bar.style.borderLeft = `4px solid ${kind === "bad" ? "#b91c1c" : kind === "ok" ? "#1f9d55" : "#1d4ed8"}`;
    bar.innerHTML = html + '<div style="text-align:right;margin-top:6px"><a href="#" style="color:#6e6e73;font-size:12px">Hide</a></div>';
    bar.querySelector("a").onclick = e => { e.preventDefault(); bar.remove(); bar = null; };
  }
  const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
  function waitForResume(st) {
    const show = s => banner(`<b>Job Hunter is tailoring your resume and cover letter</b><br>${esc(s.job || "this job")}<br>` +
      `<span style="color:#6e6e73">${esc(s.step || "Starting…")}${s.elapsed ? ` · ${Math.round(s.elapsed / 60)} min` : ""}. Usually 5–10 minutes. ` +
      `Keep this tab open: it fills itself when the resume is ready.</span>`);
    show(st);
    clearInterval(polling);
    polling = setInterval(async () => {
      const r = await chrome.runtime.sendMessage({cmd: "prepStatus"});
      if (!r || r.error) return banner(`<b>Job Hunter:</b> ${esc(r ? r.error : "lost touch with Job Hunter")}`, "bad"), clearInterval(polling);
      if (r.state === "tailoring") return show(r);
      clearInterval(polling);
      if (r.state === "ready_waiting") return banner(`<b>Your resume and cover letter are ready.</b><br><span style="color:#6e6e73">` +
        `Click the site's Apply button (on SmartRecruiters: I'm interested). Job Hunter fills the form as soon as it opens.</span>`, "ok"), watchForm();
      if (r.state === "filled") return banner(`<b>Resume ready and the form is filled</b> (${r.filled} fields${r.attached ? `, attached ${esc(r.attached)}` : ""}).` +
        `<br><span style="color:#6e6e73">Check everything, then press the site's Submit yourself. Click the Job Hunter icon for what's left and "I sent it".</span>`, "ok");
      banner(`<b>Job Hunter didn't fill this one:</b> ${esc(r.why || r.error || r.state)}`, "bad");
    }, 15000);
  }

  function markLeft() {  // required questions still empty: yours (orange)
    let n = 0;
    for (const f of self.JH_SCAN()) {
      const choice = f.type === "radio" || f.type === "checkbox" || f.type === "button";  // their value is set even when unticked
      if (!f.required || f.checked || f.shown || f.type === "file" || (!choice && f.value)) continue;
      const group = (f.type === "radio" || f.type === "checkbox") && f.name && deepAll(`input[name="${CSS.escape(f.name)}"]`).some(x => x.checked);
      if (group) continue;
      mark(byId(f.id), "left", "Left for you"); n++;
    }
    return n;
  }

  // what the form holds when you press its Submit: kept so "I sent it" records your answers and learns your typing
  addEventListener("submit", () => chrome.runtime.sendMessage({cmd: "snapshot", fields: self.JH_SCAN()}), true);
  addEventListener("click", e => {
    const b = e.target.closest && e.target.closest('button, input[type=submit], [role=button]');
    if (b && /submit|apply|send/i.test(b.innerText || b.value || "")) chrome.runtime.sendMessage({cmd: "snapshot", fields: self.JH_SCAN()});
  }, true);

  // On a job's description page: wait for its application form to appear (a pop-up, or the next page), then say so
  let watching = null;
  function watchForm() {  // fires when more fields show up than the page had (a search box doesn't count)
    clearInterval(watching);
    const until = Date.now() + 20 * 60 * 1000;
    const count = () => deepAll("input:not([type=hidden]):not([type=search]), textarea, select").filter(e => shown(e) || e.type === "file").length;
    const base = count();
    watching = setInterval(() => {
      if (count() > base) { clearInterval(watching); chrome.runtime.sendMessage({cmd: "formAppeared"}); }
      else if (Date.now() > until) clearInterval(watching);
    }, 2000);
  }

  self.__jh = {scan: () => self.JH_SCAN(), markLeft, messageBox, text: () => (document.body && document.body.innerText || "").slice(0, 20000)};
  chrome.runtime.onMessage.addListener((m, _sender, reply) => {
    if (m.cmd === "wait") { if (self === top) waitForResume(m.state); reply({}); return false; }
    if (m.cmd === "watch") { if (self === top) watchForm(); reply({}); return false; }
    if (m.cmd === "note") { if (self === top) banner(m.html, m.kind); reply({}); return false; }
    if (m.cmd === "run") { run(m.steps, m.folder, m.kind || "filled").then(reply); return true; }
    if (m.cmd === "upload") { reply({ok: upload(m.id, m.name, m.b64)}); return false; }
    return false;
  });
})();
