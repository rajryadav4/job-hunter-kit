// The extension's window: Apply for this job, Ask Claude for the rest, I sent it. Submit is always yours.
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
let tabId = null;
const BUILD = 12;  // must match background.js
$("settings").onclick = e => { e.preventDefault(); chrome.runtime.openOptionsPage(); };
const RELOAD = "The extension was updated but Chrome is still running the old version. Open chrome://extensions and click the " +
  "reload arrow on Job Hunter, then reload this page and try again.";
const send = async m => {
  try {
    const r = await chrome.runtime.sendMessage({...m, tabId});
    return r === undefined || r === null && m.cmd !== "state" ? {error: RELOAD} : r;
  } catch (e) {
    return {error: RELOAD};
  }
};
// the steps of what it's doing, as the background reports them
let steps = [];
chrome.runtime.onMessage.addListener(m => {
  if (m.cmd !== "step" || m.tabId !== tabId || !$("steps")) return;
  steps.push(m.text);
  $("steps").innerHTML = steps.map((s, i) => `<li class="${i < steps.length - 1 ? "ok" : ""}">${i < steps.length - 1 ? "✓ " : spinner}${esc(s)}</li>`).join("");
});
const show = html => { $("body").innerHTML = html; };
const spinner = '<span style="display:inline-block;width:12px;height:12px;border:2px solid currentColor;border-right-color:transparent;' +
  'border-radius:50%;animation:spin 1s linear infinite;vertical-align:-1px;margin-right:6px"></span><style>@keyframes spin{to{transform:rotate(360deg)}}</style>';

function list(title, rows, cls = "") {
  return rows.length ? `<p><b>${title}</b></p><ul class="${cls}">${rows.slice(0, 12).map(r => `<li>${esc(r)}</li>`).join("")}${rows.length > 12 ? `<li>and ${rows.length - 12} more</li>` : ""}</ul>` : "";
}

const SENT = `<p class="mute">Check everything on the page, then press the site's own Submit (or Send). After the site confirms it, come back here:</p>
  <button class="primary" id="sent">I sent it</button>`;

function result(r) {
  if (r.error) return show(`<p class="bad">${esc(r.error)}</p><button id="again">Try again</button>`), bind();
  if (r.job && r.job.title) $("title").textContent = r.job.company ? `${r.job.title} @ ${r.job.company}` : r.job.title;
  if (r.blocked && r.old) return show(`<p class="bad">Not filled: ${esc(r.blocked)}.</p>
    <p>Everything else about this job passes your rules. Still want it? Job Hunter tailors your resume (if it isn't made yet)
       and fills the form; it's marked as your choice, and the automatic runs keep skipping old postings.</p>
    <button class="primary" id="anyway">Apply anyway</button>`), bind(r);
  if (r.blocked) return show(`<p class="bad">Not filled: ${esc(r.blocked)}.</p>`);
  if (r.waiting) return show((r.preparing ? `<p>${spinner}<b>Tailoring your resume and cover letter</b> for ${esc(r.preparing.job || "this job")}
      (usually 5–10 minutes).</p>` : `<p class="ok"><b>Your tailored resume and cover letter are ready.</b></p>`)
    + `<p>This page is the job's description. <b>Click the site's Apply button</b> (on SmartRecruiters it's <b>I'm interested</b>).
       Job Hunter fills the form and attaches both files as soon as it opens, in this tab or the one it opens.</p>
       <p class="mute">A bar on the page tells you when it's done. You can close this window.</p>`);
  if (r.preparing) return show(`<p>${spinner}<b>Tailoring your resume and cover letter</b> for ${esc(r.preparing.job || "this job")}.</p>
    <p class="mute">${esc(r.preparing.step || "Starting…")}. It usually takes 5–10 minutes. You can close this window: the bar on the page
    shows progress, and the page fills itself (with both files attached) when the resume is ready.</p>`);
  if (r.quick && r.job) r.job.warnings = ["quick fill: your general resume, not one tailored to this job"];
  if (r.yc) return show(`<p class="ok"><b>Claude wrote your note</b> (purple on the page) from your master resume:</p>
    <p style="white-space:pre-wrap;border-left:3px solid #7c3aed;padding-left:8px">${esc(r.note)}</p>
    ${(r.failed || []).length ? `<p class="bad">Couldn't put it in the box: paste it yourself.</p>` : ""}
    <p class="mute">Read it and change anything that isn't you.</p>` + SENT), bind();
  const left = [...(r.todo || []).map(([q, w]) => `${q}: ${w}`), ...(r.unmatched || []), ...(r.failed || []).map(([q, w]) => `${q}: ${w}`)];
  show((r.job.warnings || []).map(w => `<p class="warn">Check first: ${esc(w)}.</p>`).join("")
    + `<p class="ok"><b>Filled ${r.filled.length} field${r.filled.length === 1 ? "" : "s"}.</b></p>`
    + (r.attached && r.attached.length ? `<p class="ok">Attached: ${r.attached.map(esc).join(", ")}</p>` : "")
    + (r.left ? `<p class="warn">${r.left} required question${r.left === 1 ? "" : "s"} still empty (orange on the page).</p>` : "")
    + list("Left for you", [...new Set(left)], "mute")
    + `<button id="claude"${left.length || r.left ? "" : " hidden"}>Ask Claude for the rest</button>` + SENT);
  bind();
}

function bind(r) {
  if ($("again")) $("again").onclick = go;
  if ($("anyway")) $("anyway").onclick = async e => {
    await allowHere();
    steps = [];
    show(`<ul id="steps" style="list-style:none;padding-left:0"><li>${spinner}Applying anyway…</li></ul>`);
    result(await send({cmd: "allowOld", folder: r && r.job && r.job.folder}));
  };
  if ($("claude")) $("claude").onclick = async () => {
    $("claude").disabled = true; $("claude").innerHTML = spinner + "Claude is answering… (up to a minute)";
    const r = await send({cmd: "claude"});
    $("claude").outerHTML = r.error ? `<p class="bad">${esc(r.error)}</p>` :
      `<p class="${r.answers ? "ok" : "mute"}">${r.answers ? `Claude answered ${r.answers} (purple): read each one.` : "Claude couldn't answer any of them truthfully from your bank: they're yours."}`
      + `${r.left ? ` ${r.left} required still empty.` : ""}</p>`;
  };
  if ($("sent")) $("sent").onclick = async () => {
    $("sent").disabled = true;
    const r = await send({cmd: "sent"});
    show(r.error ? `<p class="bad">${esc(r.error)}</p>` : r.already ? `<p class="ok">Already recorded as sent.</p>` :
      `<p class="ok"><b>Recorded as sent.</b></p>` + (r.confirmed ? "" : `<p class="warn">The page didn't show a confirmation, so it's marked to check your email.</p>`));
  };
}

let tabUrl = "";
async function allowHere() {
  // lets Job Hunter carry on by itself on this site after its Apply button opens the form (Chrome asks once per site;
  // asked straight from your click, as Chrome requires). Declined: it still fills whenever you click the icon.
  try {
    const origin = new URL(tabUrl).origin + "/*";
    if (origin.startsWith("https://")) await chrome.permissions.request({origins: [origin]});
  } catch (e) { /* not allowed here */ }
}

async function go(e, cmd = "apply") {
  if (e) await allowHere();
  steps = [];
  show(`<ul id="steps" style="list-style:none;padding-left:0"><li>${spinner}Starting…</li></ul>`);
  const r = await send({cmd});
  const done = steps.length ? `<details style="margin-top:8px"><summary class="mute">What it did (${steps.length} steps)</summary>
    <ul class="mute">${steps.map(s => `<li>${esc(s)}</li>`).join("")}</ul></details>` : "";
  result(r);
  if (done) $("body").insertAdjacentHTML("beforeend", done);
}

(async () => {
  const [tab] = await chrome.tabs.query({active: true, currentWindow: true});
  tabId = tab.id;
  tabUrl = tab.url || "";
  show(`<p class="mute">${spinner}Connecting to Job Hunter on this Mac…</p>`);
  const hello = await send({cmd: "hello"});
  if (hello.error) return show(`<p class="bad">${esc(hello.error)}</p>`);
  if (hello.build !== BUILD) return show(`<p class="bad">${esc(RELOAD)}</p>`);
  const st = (await send({cmd: "state"})) || {};
  const base = (await send({cmd: "base"})) || {};
  if (st.preparing || st.pending) return go();  // still tailoring, or this tab is waiting for its job's form: carry on
  show((st.filled ? `<p class="mute">Already filled on this tab (${st.filled.filled.length} fields).</p>` : "")
    + `<p><b>Apply with a tailored resume:</b> checks your rules, tailors your resume and cover letter to this job if they aren't
       made yet (5–10 minutes), then fills the application and attaches both. On a YC job it writes your note to the founders.</p>`
    + `<button class="primary" id="go">${st.filled ? "Fill again" : "Apply with a tailored resume"}</button>`
    + `<p style="margin-top:12px"><b>Quick fill:</b> right away, with your answers and your general resume
       ${base.name ? `(<span class="mute">${esc(base.name)}</span>)` : `(<a href="#" id="setBase">add it in Settings</a> first, or attach one yourself)`}. No tailoring.</p>`
    + `<button id="quick">Quick fill</button>`
    + (st.filled ? `<button id="sent">I sent it</button>` : "")
    + `<p class="mute" style="margin-top:10px">Neither one presses Submit: that's yours.</p>`);
  $("go").onclick = go;
  $("quick").onclick = e => go(e, "quick");
  if ($("setBase")) $("setBase").onclick = e => { e.preventDefault(); chrome.runtime.openOptionsPage(); };
  bind();
})();
