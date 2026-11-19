const $ = id => document.getElementById(id);
chrome.storage.local.get(["key", "server"]).then(({key, server}) => { $("key").value = key || ""; $("server").value = server || ""; });
$("save").onclick = async () => {
  const key = $("key").value.trim(), server = $("server").value.trim().replace(/\/+$/, "");
  if (server && !/^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/.test(server)) { $("msg").textContent = "The address must be this Mac (http://127.0.0.1:PORT)."; return; }
  await chrome.storage.local.set({key, server});
  $("msg").textContent = "Testing…";
  const r = await chrome.runtime.sendMessage({cmd: "hello"});
  $("msg").textContent = r.error ? r.error : `Connected. ${r.jobs.length} tailored job${r.jobs.length === 1 ? "" : "s"} waiting.`;
};

chrome.storage.local.get("base").then(({base}) => { if (base) $("baseNow").textContent = `Now: ${base.name}. Pick another file to replace it.`; });
$("base").onchange = async () => {
  const f = $("base").files[0];
  if (!f) return;
  if (!/\.pdf$/i.test(f.name) || f.size > 5_000_000) { $("baseNow").textContent = "Pick a PDF under 5 MB."; return; }
  const buf = new Uint8Array(await f.arrayBuffer());
  let s = ""; for (let i = 0; i < buf.length; i += 0x8000) s += String.fromCharCode(...buf.subarray(i, i + 0x8000));
  await chrome.storage.local.set({base: {name: f.name, b64: btoa(s)}});
  $("baseNow").textContent = `Saved: ${f.name}. Quick fill will attach it.`;
};
