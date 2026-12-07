// Talks to Job Hunter on this Mac (the dashboard, 127.0.0.1) with your key, and runs a fill on the tab you're on.
// It never presses Submit: you check the form and send it yourself.
const SERVER = "http://127.0.0.1:8787";
const BUILD = 12;  // the popup checks it: Chrome keeps running the old background until the extension is reloaded
const sleep = ms => new Promise(r => setTimeout(r, ms));
// What it's doing right now, shown step by step in the popup
const step = (tabId, text) => chrome.runtime.sendMessage({cmd: "step", tabId, text}).catch(() => {});

async function api(path, body, seconds = 30) {
  const {key, server} = await chrome.storage.local.get(["key", "server"]);
  if (!key) throw new Error("Not connected yet: open Settings and paste the key from the Job Hunter dashboard.");
  let r;
  try {
    r = await fetch((server || SERVER) + path, {method: body === undefined ? "GET" : "POST", signal: AbortSignal.timeout(seconds * 1000),
      headers: {"Content-Type": "application/json", "X-JH-Key": key, "X-Job-Hunter": "1"},
      body: body === undefined ? undefined : JSON.stringify(body)});
  } catch (e) {
    throw new Error(e.name === "TimeoutError" ? `Job Hunter didn't answer within ${seconds} seconds. Is the Mac busy? Try again.`
      : "Can't reach Job Hunter on this Mac. Is the Job Hunter app (dashboard) running?");
  }
  if (path.startsWith("/api/ext/file")) {
    if (!r.ok) throw new Error((await r.json()).error || "Couldn't get the file");
    return r.arrayBuffer();
  }
  const d = await r.json();
  if (!r.ok) throw new Error(d.error || `Job Hunter said ${r.status}`);
  return d;
}

const b64 = buf => { let s = ""; const a = new Uint8Array(buf); for (let i = 0; i < a.length; i += 0x8000) s += String.fromCharCode(...a.subarray(i, i + 0x8000)); return btoa(s); };

async function inject(tabId) {
  await chrome.scripting.executeScript({target: {tabId, allFrames: true}, files: ["scan.js", "content.js"]}).catch(() => {});
}

async function scan(tabId) {  // every frame we may read (the page, plus an embedded Greenhouse/Ashby/... form)
  const res = await chrome.scripting.executeScript({target: {tabId, allFrames: true}, func: () => self.__jh ? self.__jh.scan() : null}).catch(() => []);
  return res.filter(r => Array.isArray(r.result) && r.result.length).map(r => ({frameId: r.frameId, fields: r.result}));
}

async function runSteps(tabId, frames, folder, kind) {
  const done = [], failed = [], trace = [], empty = [];
  for (const fr of frames) {
    if (!fr.steps.length) continue;
    const r = await chrome.tabs.sendMessage(tabId, {cmd: "run", steps: fr.steps, folder, kind}, {frameId: fr.frameId}).catch(() => null);
    if (r) { done.push(...r.done); failed.push(...r.failed); trace.push(...(r.trace || [])); empty.push(...(r.empty || [])); }
  }
  if (folder && (failed.length || empty.length)) {  // the fill report: what didn't take, and how those fields are built
    const tab = await chrome.tabs.get(tabId).catch(() => ({}));
    api("/api/ext/report", {folder, url: tab.url || "", kind, done: done.map(([q]) => q), failed, trace, empty,
                            fields: frames.map(fr => ({frameId: fr.frameId, steps: fr.steps.map(s => ({label: s.label, do: s.do}))}))}).catch(() => {});
  }
  return {done, failed};
}

const isYC = url => /(^|\.)(workatastartup\.com|ycombinator\.com)$/.test(new URL(url).hostname);
const pageText = async tabId => (await chrome.scripting.executeScript({target: {tabId}, func: () => self.__jh ? self.__jh.text() : document.body.innerText.slice(0, 20000)})
  .catch(() => [{result: ""}]))[0].result || "";

// Apply for this job: a YC page gets a note from Claude; any other page is filled with the resume and cover letter
// tailored for it (made first, with a bar on the page, when there isn't one yet). Submit is always yours.
const pendKey = tabId => `pend${tabId}`;
const pending = async tabId => {  // this tab is waiting for its job's form: {folder} or {prepUrl} (being tailored)
  const p = (await chrome.storage.session.get(pendKey(tabId)))[pendKey(tabId)];
  return p && p.until > Date.now() ? p : null;
};
const setPending = (tabId, p) => chrome.storage.session.set({[pendKey(tabId)]: {...p, until: Date.now() + 30 * 60 * 1000}});

async function apply(tabId) {
  const tab = await chrome.tabs.get(tabId);
  if (isYC(tab.url)) return yc(tabId);
  const pend = await pending(tabId);
  let r = await fill(tabId);  // this page's own job first (its link, or its title)
  if ((r.nojob || (r.noform && !r.job)) && pend && pend.folder) r = await fill(tabId, pend.folder);  // the job you started on
  else if (pend && !r.noform) await chrome.storage.session.remove(pendKey(tabId));  // another job now: forget the old one
  if (r.noform && r.job && !r.blocked) return waitForForm(tabId, r.job, null);
  if (!r.nojob && !(r.noform && !r.job)) return r;
  step(tabId, "No resume for this job yet: reading the posting and checking it against your rules");
  await inject(tabId);
  const url = (pend && pend.prepUrl) || tab.url;
  const st = await api("/api/ext/prepare", {url, title: tab.title, text: await pageText(tabId)}, 90);
  if (r.noform && st.state === "tailoring") return waitForForm(tabId, null, {url, st});
  if (r.noform && st.state === "ready") return waitForForm(tabId, {folder: st.folder, title: st.job || "this job", company: ""}, null);
  return started(tabId, st);
}

// A description page (the form opens behind the site's Apply / "I'm interested"): remember the job for this tab,
// watch for the form, and fill it when it appears, here or in the tab it opens
async function waitForForm(tabId, job, prep) {
  await setPending(tabId, job ? {folder: job.folder} : {prepUrl: prep.url});
  await chrome.tabs.sendMessage(tabId, {cmd: "watch"}, {frameId: 0}).catch(() => {});
  if (prep) {
    await chrome.storage.session.set({[`prep${tabId}`]: true});
    await chrome.tabs.sendMessage(tabId, {cmd: "wait", state: prep.st}, {frameId: 0}).catch(() => {});
  }
  return {waiting: true, job, preparing: prep ? prep.st : null};
}

async function runPending(tabId) {  // the form may be here now
  const pend = await pending(tabId);
  if (!pend) return;
  const ok = await chrome.scripting.executeScript({target: {tabId, allFrames: true}, files: ["scan.js", "content.js"]}).then(() => true, () => false);
  if (!ok) {  // a site Chrome hasn't let the extension into: one click on the icon (it says Fill) does it
    chrome.action.setBadgeBackgroundColor({tabId, color: "#1f9d55"});
    return chrome.action.setBadgeText({tabId, text: "Fill"});
  }
  const frames = await scan(tabId);
  if (!frames.reduce((k, fr) => k + fr.fields.length, 0)) {
    await chrome.tabs.sendMessage(tabId, {cmd: "watch"}, {frameId: 0}).catch(() => {});
    return;
  }
  let folder = pend.folder;
  if (!folder) {
    const st = await api("/api/ext/prepare", {url: pend.prepUrl}, 30).catch(e => ({state: "failed", why: e.message}));
    if (st.state === "tailoring") {
      await chrome.storage.session.set({[`prep${tabId}`]: true});
      return chrome.tabs.sendMessage(tabId, {cmd: "wait", state: st}, {frameId: 0}).catch(() => {});
    }
    if (st.state !== "ready") return note(tabId, `<b>Job Hunter didn't fill this one:</b> ${st.why || st.state}${ANYWAY(st)}`, "bad");
    folder = st.folder;
  }
  const r = await fill(tabId, folder, true);
  if (r.noform) return chrome.tabs.sendMessage(tabId, {cmd: "watch"}, {frameId: 0}).catch(() => {});  // not the form yet
  if (r.mismatch) {  // a form that doesn't show the job you started on: yours to say
    chrome.action.setBadgeBackgroundColor({tabId, color: "#d97706"});
    chrome.action.setBadgeText({tabId, text: "?"});
    return note(tabId, `<b>Is this the application for ${r.job.title} @ ${r.job.company}?</b><br><span style="color:#6e6e73">` +
      `The page doesn't show that job, so Job Hunter didn't fill it. If it is, click the Job Hunter icon.</span>`);
  }
  await chrome.storage.session.remove(pendKey(tabId));
  chrome.action.setBadgeText({tabId, text: ""});
  if (r.error || r.blocked) return note(tabId, `<b>Job Hunter didn't fill this one:</b> ${r.error || r.blocked}${ANYWAY(r)}`, "bad");
  note(tabId, `<b>Filled ${r.filled.length} fields</b>${r.attached.length ? `, attached ${r.attached.join(", ")}` : ""}.<br>` +
       `<span style="color:#6e6e73">Check everything, then press the site's Submit (or Next) yourself. On a form with more pages, ` +
       `click the Job Hunter icon again on each one.</span>`, "ok");
}
const ANYWAY = r => r.old ? "<br><span style=\"color:#6e6e73\">Only its age stops it: click the Job Hunter icon to apply anyway.</span>" : "";
const note = (tabId, html, kind) => chrome.tabs.sendMessage(tabId, {cmd: "note", html, kind}, {frameId: 0}).catch(() => {});

chrome.tabs.onUpdated.addListener(async (tabId, info) => {  // the site's Apply took this tab to the form page
  if (info.status === "complete" && await pending(tabId)) setTimeout(() => runPending(tabId), 2500);
});
chrome.tabs.onCreated.addListener(async tab => {  // ...or opened it in a new tab
  const p = tab.openerTabId && await pending(tab.openerTabId);
  if (p) await chrome.storage.session.set({[pendKey(tab.id)]: p});
});

async function started(tabId, st) {
  if (st.state === "ready") return fill(tabId);
  if (st.state === "tailoring") {
    await chrome.storage.session.set({[`prep${tabId}`]: true});
    await chrome.tabs.sendMessage(tabId, {cmd: "wait", state: st}, {frameId: 0}).catch(() => {});
    return {preparing: st};
  }
  return {blocked: st.why || "it doesn't pass your rules", old: !!st.old, job: st.job ? {title: st.job, company: ""} : null};
}

// "Apply anyway" in the popup: your tap lifts the age rule for this one job (all your other rules stay), then it
// carries on as usual: tailors if needed and fills. Submit is still yours.
async function allowOld(tabId, folder) {
  const tab = await chrome.tabs.get(tabId);
  const pend = await pending(tabId);
  await api("/api/ext/allow_old", {url: (pend && pend.prepUrl) || tab.url, folder: folder || null});
  return apply(tabId);
}

async function prepStatus(tabId) {  // asked every 15 s by the bar on the page while the resume is tailored
  const tab = await chrome.tabs.get(tabId);
  const pend = await pending(tabId);
  const st = await api("/api/ext/prepare", {url: (pend && pend.prepUrl) || tab.url, title: tab.title});
  if (st.state === "tailoring") return st;
  await chrome.storage.session.remove(`prep${tabId}`);
  if (st.state !== "ready") return st;
  if (pend) {  // still on the description page: fill when the form opens
    await setPending(tabId, {folder: st.folder});
    const frames = await scan(tabId);
    if (frames.reduce((k, fr) => k + fr.fields.length, 0) < 3) return {state: "ready_waiting"};
  }
  const r = await fill(tabId, st.folder);
  if (r.error || r.blocked) return {state: "failed", why: r.error || r.blocked};
  return {state: "filled", filled: r.filled.length, attached: r.attached.join(", ")};
}

async function yc(tabId) {
  const tab = await chrome.tabs.get(tabId);
  step(tabId, "YC job: looking for the application's message box");
  await inject(tabId);
  const res = await chrome.scripting.executeScript({target: {tabId, allFrames: true}, func: () => self.__jh ? self.__jh.messageBox() : null}).catch(() => []);
  const box = res.find(r => r.result);
  if (!box) return {error: "Open the application box first: click the site's Apply button so the message box shows, then click Apply for this job again."};
  step(tabId, "Taking a screenshot of the job");
  const shot = await chrome.tabs.captureVisibleTab(tab.windowId, {format: "png"}).catch(() => "");
  step(tabId, "Claude is writing your note from the job and your master resume (about 30-90 seconds)");
  const r = await api("/api/ext/yc", {url: tab.url, text: await pageText(tabId), shot}, 330);
  if (r.blocked) return {blocked: r.blocked, job: r.job ? {title: r.job, company: ""} : null};
  const run = await runSteps(tabId, [{frameId: box.frameId, steps: [{id: box.result, do: "fill", label: "Note to the founders", value: r.note}]}], r.folder, "claude");
  await chrome.storage.session.set({[`tab${tabId}`]: {folder: r.folder, filled: run.done}});
  return {yc: true, job: {title: r.job, company: ""}, note: r.note, failed: run.failed};
}

async function fill(tabId, folder, check = false) {
  const tab = await chrome.tabs.get(tabId);
  step(tabId, "Reading the application form on this page");
  await inject(tabId);
  let frames = await scan(tabId);
  const count = frames.reduce((k, fr) => k + fr.fields.length, 0);
  if (!count) {  // the job's description page, not its form
    step(tabId, "No application form on this page yet: finding the job");
    const p = await api("/api/ext/plan", {url: tab.url, folder, frames: []});
    return {noform: true, job: p.job, blocked: p.blocked, old: !!p.old};
  }
  const n = frames.reduce((k, fr) => k + fr.fields.length, 0);
  step(tabId, `Found ${n} field${n === 1 ? "" : "s"}. Finding this job's tailored resume and checking your rules (eligible, not sent before, not too old)`);
  const page = `${tab.title}\n${await pageText(tabId)}`;  // a form on another site than the posting: found by the job's title
  let plan = await api("/api/ext/plan", {url: tab.url, folder, frames, page, check});
  if (!plan.job) return {nojob: true};
  if (plan.mismatch) return {mismatch: true, job: plan.job};
  if (plan.blocked) return {job: plan.job, blocked: plan.blocked, old: !!plan.old};
  folder = plan.job.folder;
  step(tabId, `Job: ${plan.job.title} @ ${plan.job.company}`);
  if (count < 3 && !plan.frames.some(fr => fr.steps.length)) return {noform: true, job: plan.job};  // a search box, a newsletter
  const uploads = plan.frames.flatMap(fr => fr.steps.filter(s => s.do === "upload").map(s => ({...s, frameId: fr.frameId})));
  const sent = [], attachFailed = [];
  for (const u of uploads) {
    const name = (u.file === "cover" ? plan.job.cover : plan.job.resume) || "resume.pdf";
    step(tabId, `Attaching your ${u.file === "cover" ? "cover letter" : "resume"} (${name})`);
    const buf = await api(`/api/ext/file?folder=${encodeURIComponent(folder)}&kind=${u.file}`);
    const r = await chrome.tabs.sendMessage(tabId, {cmd: "upload", id: u.id, name, b64: b64(buf)}, {frameId: u.frameId}).catch(() => null);
    if (r && r.ok) sent.push([u.label, name]); else attachFailed.push([u.label, `couldn't attach ${name}: attach it yourself`]);
  }
  if (!uploads.some(u => u.file === "resume")) attachFailed.push(["Resume", "no upload box on this page (fine if it's already attached; some forms ask on a later page)"]);
  if (sent.length) {  // newer Greenhouse and Ashby forms read the resume and re-draw: wait, then plan again
    step(tabId, "Waiting for the form to read your resume (it may fill some fields itself)");
    await sleep(3500);
    frames = await scan(tabId);
    plan = await api("/api/ext/plan", {url: tab.url, folder, frames, uploaded: true});
  }
  const todo = plan.frames.reduce((k, fr) => k + fr.steps.filter(s => s.do !== "upload").length, 0);
  step(tabId, `Filling ${todo} answer${todo === 1 ? "" : "s"} one at a time (each dropdown waits for its list to load)`);
  const res = await runSteps(tabId, plan.frames.map(fr => ({...fr, steps: fr.steps.filter(s => s.do !== "upload")})), folder, "filled");
  if (res.failed.some(([, why]) => /form changed/.test(why))) {  // picking a country re-drew the address fields: once more
    step(tabId, "The form re-drew some fields: reading it again and filling what's still empty");
    await sleep(800);
    const done = new Set(res.done.map(([q]) => q));
    plan = await api("/api/ext/plan", {url: tab.url, folder, frames: await scan(tabId), page, uploaded: true});
    const again = await runSteps(tabId, (plan.frames || []).map(fr => ({...fr, steps: fr.steps.filter(s => s.do !== "upload" && !done.has(s.label))})),
                                 folder, "filled");
    res.failed = res.failed.filter(([q, why]) => !/form changed/.test(why) && !again.done.some(([d]) => d === q)).concat(again.failed);
    res.done.push(...again.done);
  }
  step(tabId, "Marking the questions left for you");
  const left = await markLeft(tabId);
  const state = {folder, filled: [...sent, ...res.done]};
  await chrome.storage.session.set({[`tab${tabId}`]: state});
  return {job: plan.job, filled: state.filled, attached: sent.map(s => s[1]), failed: [...attachFailed, ...res.failed],
          todo: plan.todo, unmatched: plan.unmatched, left};
}

// Quick fill: your answers and your general resume (Settings), no tailoring. Same rules, same "I sent it".
async function quick(tabId) {
  const tab = await chrome.tabs.get(tabId);
  await chrome.storage.session.remove(pendKey(tabId));  // you chose Quick fill here: no job waits in this tab any more
  const {base} = await chrome.storage.local.get("base");
  step(tabId, "Quick fill (no tailoring): reading the application form");
  await inject(tabId);
  let frames = await scan(tabId);
  if (frames.reduce((k, fr) => k + fr.fields.length, 0) < 3)
    return {error: "No application form on this page yet. Click the site's Apply button (on SmartRecruiters: I'm interested), then Quick fill."};
  step(tabId, "Checking your rules (not sent before) and planning your answers");
  let plan = await api("/api/ext/quick", {url: tab.url, title: tab.title, frames});
  if (plan.blocked) return {blocked: plan.blocked};
  const folder = plan.job.folder, sent = [], attachFailed = [];
  for (const fr of plan.frames) for (const u of fr.steps.filter(s => s.do === "upload")) {
    if (!base) { attachFailed.push([u.label, "no general resume yet: add it in the extension's Settings, or attach one yourself"]); continue; }
    step(tabId, `Attaching your general resume (${base.name})`);
    const r = await chrome.tabs.sendMessage(tabId, {cmd: "upload", id: u.id, name: base.name, b64: base.b64}, {frameId: fr.frameId}).catch(() => null);
    if (r && r.ok) sent.push([u.label, base.name]); else attachFailed.push([u.label, `couldn't attach ${base.name}: attach it yourself`]);
  }
  if (sent.length) {
    step(tabId, "Waiting for the form to read your resume");
    await sleep(3500);
    frames = await scan(tabId);
    plan = await api("/api/ext/quick", {url: tab.url, title: tab.title, frames, uploaded: true});
  }
  const todo = plan.frames.reduce((k, fr) => k + fr.steps.filter(s => s.do !== "upload").length, 0);
  step(tabId, `Filling ${todo} answer${todo === 1 ? "" : "s"} from your answers file`);
  const res = await runSteps(tabId, plan.frames.map(fr => ({...fr, steps: fr.steps.filter(s => s.do !== "upload")})), folder, "filled");
  step(tabId, "Marking the questions left for you");
  const left = await markLeft(tabId);
  await chrome.storage.session.set({[`tab${tabId}`]: {folder, filled: [...sent, ...res.done]}});
  return {quick: true, job: plan.job, filled: [...sent, ...res.done], attached: sent.map(s => s[1]), failed: [...attachFailed, ...res.failed],
          todo: plan.todo, unmatched: plan.unmatched, left};
}

async function markLeft(tabId) {
  const res = await chrome.scripting.executeScript({target: {tabId, allFrames: true}, func: () => self.__jh ? self.__jh.markLeft() : 0}).catch(() => []);
  return res.reduce((n, r) => n + (r.result || 0), 0);
}

async function askClaude(tabId) {
  const st = (await chrome.storage.session.get(`tab${tabId}`))[`tab${tabId}`];
  if (!st) return {error: "Fill the form first."};
  const frames = await scan(tabId);
  const choice = f => ["radio", "checkbox", "button"].includes(f.type);  // their value is set even when unticked
  const empty = f => !f.checked && !f.shown && f.type !== "file" && (choice(f) || !f.value);
  const asks = new Map();  // question -> {frameId, fields}
  for (const fr of frames) for (const f of fr.fields) {
    const q = f.label || f.name;
    if (!q || !empty(f)) continue;
    if (choice(f) && fr.fields.some(x => (x.label || x.name) === q && x.checked)) continue;
    const a = asks.get(q) || {q, type: f.type, required: false, options: [], frameId: fr.frameId, fields: []};
    a.required = a.required || f.required;
    if (f.option) a.options.push(f.option); else if (f.options && f.options.length) a.options = f.options;
    a.fields.push(f);
    asks.set(q, a);
  }
  if (!asks.size) return {answers: 0};
  step(tabId, `Claude is answering ${asks.size} question${asks.size === 1 ? "" : "s"} from your master resume and answers (up to a minute or two)`);
  const {answers} = await api("/api/ext/suggest", {folder: st.folder, questions: [...asks.values()].map(({q, type, required, options}) => ({q, type, required, options}))}, 330);
  const byFrame = {};
  for (const [q, ans] of Object.entries(answers || {})) {
    const a = asks.get(q); if (!a) continue;
    const steps = byFrame[a.frameId] = byFrame[a.frameId] || [];
    const f = a.fields[0];
    if (["radio", "checkbox", "button"].includes(f.type)) {
      const parts = String(ans).split(";").map(x => x.trim().toLowerCase());
      for (const o of a.fields) if (parts.includes((o.option || "").trim().toLowerCase()))
        steps.push({id: o.id, do: o.type === "button" ? "click" : "check", label: q, value: o.option});
    } else if (f.type === "select-one") {
      const o = f.options.find(x => x.trim().toLowerCase() === String(ans).trim().toLowerCase());
      if (o) steps.push({id: f.id, do: "select", label: q, value: o.trim()});
    } else if (f.type === "listbox" || f.role === "combobox") {
      steps.push({id: f.id, do: f.type === "listbox" ? "listbox" : "combobox", label: q, value: String(ans), alt: ""});
    } else {
      steps.push({id: f.id, do: "fill", label: q, value: String(ans)});
    }
  }
  const res = await runSteps(tabId, Object.entries(byFrame).map(([frameId, steps]) => ({frameId: +frameId, steps})), st.folder, "claude");
  st.filled.push(...res.done);
  await chrome.storage.session.set({[`tab${tabId}`]: st});
  return {answers: res.done.length, failed: res.failed, left: await markLeft(tabId)};
}

async function iSentIt(tabId) {
  const st = (await chrome.storage.session.get(`tab${tabId}`))[`tab${tabId}`];
  if (!st) return {error: "Job Hunter didn't fill this tab, so it can't tell which job it was."};
  const texts = await chrome.scripting.executeScript({target: {tabId, allFrames: true}, func: () => self.__jh ? self.__jh.text() : ""}).catch(() => []);
  const r = await api("/api/ext/submitted", {folder: st.folder, frames: st.snapshot || [], text: texts.map(t => t.result || "").join("\n"),
                                             filled: st.filled || []});
  await chrome.storage.session.remove(`tab${tabId}`);
  return r;
}

chrome.runtime.onMessage.addListener((m, sender, reply) => {
  const go = p => { p.then(reply, e => reply({error: e.message})); return true; };
  if (m.cmd === "apply") { chrome.action.setBadgeText({tabId: m.tabId, text: ""}); return go(apply(m.tabId)); }
  if (m.cmd === "quick") return go(quick(m.tabId));
  if (m.cmd === "allowOld") return go(allowOld(m.tabId, m.folder));
  if (m.cmd === "base") return go(chrome.storage.local.get("base").then(x => ({name: x.base ? x.base.name : ""})));
  if (m.cmd === "prepStatus" && sender.tab) return go(prepStatus(sender.tab.id));
  if (m.cmd === "formAppeared" && sender.tab) return go(runPending(sender.tab.id).then(() => ({})));
  if (m.cmd === "fill") return go(fill(m.tabId, m.folder));
  if (m.cmd === "claude") return go(askClaude(m.tabId));
  if (m.cmd === "sent") return go(iSentIt(m.tabId));
  if (m.cmd === "hello") return go(api("/api/ext/hello", {}, 10).then(d => ({...d, build: BUILD})));
  if (m.cmd === "state") return go(Promise.all([chrome.storage.session.get([`tab${m.tabId}`, `prep${m.tabId}`]), pending(m.tabId)]).then(([x, p]) =>
    ({filled: x[`tab${m.tabId}`] || null, preparing: !!x[`prep${m.tabId}`], pending: !!p})));
  if (m.cmd === "pick") return go(api("/api/ext/pick", {folder: m.folder, label: m.label, value: m.value, alt: m.alt, options: m.options}));
  if (m.cmd === "snapshot" && sender.tab) {  // the form as it was when you pressed its Submit
    const k = `tab${sender.tab.id}`;
    return go(chrome.storage.session.get(k).then(async x => {
      const st = x[k]; if (!st) return {};
      st.snapshot = (st.snapshot || []).filter(f => f.frameId !== sender.frameId).concat([{frameId: sender.frameId, fields: m.fields}]);
      await chrome.storage.session.set({[k]: st});
      return {};
    }));
  }
  return false;
});
