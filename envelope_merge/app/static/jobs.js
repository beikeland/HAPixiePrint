"use strict";
const $ = s => document.querySelector(s);
const h = (tag, attrs = {}, ...kids) => { const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) k.startsWith("on") ? e.addEventListener(k.slice(2), v) : k === "class" ? e.className = v : e.setAttribute(k, v);
  for (const c of kids) e.append(c); return e; };
const S = { rows: [], names: {}, ledger: { stamps: [], expiring: [] }, plan: null, profiles: [], jobs: [], job: null, sel: new Set(), people: null, memSel: new Set(), busy: false };
const LABEL = { draft: "draft", ready: "ready to print", printing: "printing", awaiting_approval: "printed, waiting for scans", completed: "complete", cancelled: "cancelled", failed: "failed" };
const store = { get(k) { try { return localStorage.getItem(k); } catch { return null; } }, set(k, v) { try { localStorage.setItem(k, v); } catch { /* storage may be unavailable */ } } };

// ---- plumbing --------------------------------------------------------------------------------
const errText = d => !d ? "" : typeof d === "string" ? d : d.message
  ? d.message + (d.shortfall ? ": " + d.shortfall.map(x => `${x.name} (${x.country || "?"}, ${x.weight_g} g)`).join(", ") : "") : JSON.stringify(d);
async function api(path, opts) {
  const r = await fetch(path, opts);
  if (!r.ok) { let m = r.statusText; try { m = errText((await r.json()).detail) || m; } catch { /* not json */ } throw new Error(m); }
  return r.json();
}
const post = (path, body) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
const form = o => { const f = new FormData(); for (const [k, v] of Object.entries(o)) f.append(k, v); return f; };
const say = (t, cls = "err") => { const m = $("#msg"); m.className = t ? cls : ""; m.textContent = t || ""; };
const dateOf = ts => ts ? new Date(ts * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "";
const defaultWeight = () => +$("#jobw").value || 20;

function setBusy(on) { S.busy = on; renderPlan(); renderJob(); }

// ---- recipients ------------------------------------------------------------------------------
const mkRow = r => ({ lines: r.lines, country: r.country || "", source: r.source || "", base: r.base || [...r.lines], review: r.review || [], weight: "", skip: false, hist: r.hist || null, pid: r.pid || null });
const payload = () => S.rows.filter(r => !r.skip).map(r => ({ lines: r.lines.filter(l => l.trim()), country: r.country, weight: +r.weight || defaultWeight(), source: r.source, base: r.base }));

async function loadAddresses(file) {
  try {
    say("");
    const d = await api("api/addresses", { method: "POST", body: form({ file, layout: $("#layout").value, omit: $("#omit").value }) });
    store.set("layout", $("#layout").value);
    S.names = d.names; const rows = d.rows.map(mkRow);
    S.rows.push(...rows); renderRows(); await matchPeople(rows); replan();
  } catch (e) { say(e.message); }
}

async function matchPeople(rows) {
  try {
    const res = await post("api/people/match", { rows: rows.map(r => ({ lines: r.base, country: r.country, source: r.source })) });
    res.forEach((x, i) => { rows[i].hist = x; if (x.status === "same" || x.status === "changed") rows[i].lines = x.merged; });
  } catch (e) { say(e.message); }
  renderRows();
}

function histCell(r) {
  const x = r.hist, out = h("div", { class: "chips" });
  if (r.review.length) out.append(h("div", { class: "warn", title: r.review.join("; ") }, "check: " + r.review[0] + (r.review.length > 1 ? ` (+${r.review.length - 1})` : "")));
  if (!x) return out;
  const p = x.person;
  if (x.status === "memory") out.append("from memory");
  else if (x.status === "same") out.append(h("span", { class: "ok" }, `from history (mailed ${dateOf(p.last_mailed)})`));
  else if (x.status === "changed") out.append(h("span", { class: "ok" }, `changed since ${dateOf(p.last_mailed)}, new text used`));
  else if (x.status === "possible") out.append(`Possibly ${p.name} (${x.score}%) `, h("button", { onclick: async () => { await post("api/people/confirm", { name: r.base[0], person_id: p.id }); await matchPeople([r]); } }, "same person"));
  else out.append("new");
  return out;
}

function renderRows() {
  const tb = $("#rtab tbody"); tb.replaceChildren();
  S.rows.forEach((r, i) => {
    const ta = h("textarea", { rows: Math.max(3, r.lines.length) }); ta.value = r.lines.join("\n");
    ta.addEventListener("input", () => { r.lines = ta.value.split("\n"); });
    const cc = h("input", { class: "cc", maxlength: "2", value: r.country, title: S.names[r.country] || "" });
    cc.addEventListener("input", () => { r.country = cc.value.toUpperCase(); replan(); });
    const wt = h("input", { class: "wt", type: "number", min: "1", placeholder: String(defaultWeight()), value: r.weight });
    wt.addEventListener("input", () => { r.weight = wt.value; replan(); });
    const mail = h("input", { type: "checkbox", title: "Include in the job" }); mail.checked = !r.skip;
    mail.addEventListener("change", () => { r.skip = !mail.checked; renderRows(); replan(); });
    tb.append(h("tr", {}, h("td", {}, mail), h("td", {}, String(i + 1)), h("td", {}, ta), h("td", {}, cc), h("td", {}, wt), h("td", {}, histCell(r)),
      h("td", {}, h("button", { title: "Remove", onclick: () => { S.rows.splice(i, 1); renderRows(); replan(); } }, "x"))));
  });
  $("#rtab").hidden = !S.rows.length;
  const n = S.rows.filter(r => !r.skip).length;
  $("#recsum").textContent = S.rows.length ? `${n} to mail` + (n < S.rows.length ? `, ${S.rows.length - n} skipped` : "") : "";
}

// ---- recipients from memory --------------------------------------------------------------------
async function openMemory() {
  $("#mem").hidden = !$("#mem").hidden;
  if ($("#mem").hidden || S.people) return;
  try { S.people = await api("api/people/saved"); renderMemory(); } catch (e) { say(e.message); }
}
function renderMemory() {
  const q = $("#memq").value.trim().toLowerCase(), box = $("#memlist"); box.replaceChildren();
  (S.people || []).filter(p => !q || p.name.toLowerCase().includes(q)).slice(0, 200).forEach(p => {
    const cb = h("input", { type: "checkbox" }); cb.checked = S.memSel.has(p.id);
    cb.addEventListener("change", () => cb.checked ? S.memSel.add(p.id) : S.memSel.delete(p.id));
    box.append(h("label", {}, cb, h("span", {}, `${p.name} `, h("span", { class: "hint" }, `${p.country || ""} mailed ${dateOf(p.last_mailed)}`))));
  });
  if (!box.children.length) box.append(h("div", { class: "hint" }, S.people && S.people.length ? "No match." : "Nobody is remembered yet: people are remembered once their envelope is approved."));
}
function addFromMemory() {
  const have = new Set(S.rows.map(r => r.pid).filter(Boolean));
  const add = (S.people || []).filter(p => S.memSel.has(p.id) && !have.has(p.id) && p.lines.length)
    .map(p => mkRow({ lines: [...p.lines], country: p.country, source: p.source, base: p.base, pid: p.id, hist: { status: "memory" } }));
  S.memSel.clear(); S.rows.push(...add); renderMemory(); renderRows(); replan();
  if (add.length) say(`${add.length} added from memory.`, "ok");
}

// ---- stamps and the plan --------------------------------------------------------------------------
async function refreshLedger() {
  try { S.ledger = await api("api/ledger"); } catch (e) { say(e.message); }
  renderLedger(); replan();
}
async function loadStamps(file) {
  try {
    say("");
    const r = await api("api/stamps", { method: "POST", body: form({ file }) });
    S.ledger = r; renderLedger(); replan();
    say(r.batch ? `${r.new} new stamps added (${r.seen} already known).` : `Nothing new: all ${r.seen} stamps were already known.`, "ok");
  } catch (e) { say(e.message); }
}
function renderLedger() {
  const free = S.ledger.stamps.filter(s => s.status === "available" && !s.reserved_job_id), held = S.ledger.stamps.filter(s => s.status === "available" && s.reserved_job_id);
  const byW = {}; free.forEach(s => { byW[s.weight] = (byW[s.weight] || 0) + 1; });
  let t = `${free.length} stamps free` + (free.length ? ` (${Object.entries(byW).sort((a, b) => a[0] - b[0]).map(([w, n]) => `${w} g x${n}`).join(", ")})` : "");
  if (held.length) t += `, ${held.length} reserved by jobs`;
  if (S.ledger.expiring.length) t += `, ${S.ledger.expiring.length} expire within 60 days`;
  $("#ledger").textContent = t;
}

let planTimer = 0;
function replan() {
  clearTimeout(planTimer);
  planTimer = setTimeout(async () => {
    const rows = payload();
    if (!rows.length) { S.plan = null; renderPlan(); return; }
    try {
      const { plan } = await post("api/plan", { rows, auto: $("#auto").checked });
      S.plan = { found: plan.filter(Boolean).length, total: rows.length, missing: rows.filter((r, i) => !plan[i]).map(r => `${r.lines[0] || "?"} (${r.country || "?"}, ${r.weight} g)`) };
    } catch (e) { S.plan = null; say(e.message); }
    renderPlan();
  }, 200);
}
function renderPlan() {
  const p = S.plan, box = $("#planmsg"); box.replaceChildren();
  const noProfile = !$("#profile").value;
  if (p) {
    if (!p.missing.length) box.append(h("span", { class: "ok" }, `Stamps found for all ${p.total}.`));
    else box.append(h("span", { class: "err" }, `Stamps for ${p.found} of ${p.total}. Missing: ${p.missing.slice(0, 6).join(", ")}${p.missing.length > 6 ? ` and ${p.missing.length - 6} more` : ""}. `),
      h("span", { class: "hint" }, $("#auto").checked ? "Upload more stamps, or untick Mail for those." : "Upload more stamps, pair designs with countries on the main page, or tick \"any suitable stamp\"."));
  }
  const go = $("#go");
  go.disabled = S.busy || !p || p.missing.length > 0 || noProfile;
  go.textContent = p ? `Print ${p.total} envelope${p.total === 1 ? "" : "s"}` : "Print";
  go.title = noProfile ? "Create a profile (template + printer) on the main page first" : "";
}

async function loadProfiles() {
  try { S.profiles = await api("api/profiles"); } catch (e) { say(e.message); }
  const sel = $("#profile"); sel.replaceChildren(...S.profiles.map(p => h("option", { value: p.id }, p.name)));
  const keep = store.get("profile"); if (keep && S.profiles.some(p => p.id === keep)) sel.value = keep;
  renderPlan();
}

// ---- jobs ---------------------------------------------------------------------------------------
async function refreshJobs() {
  try { S.jobs = await api("api/jobs"); } catch { S.jobs = []; }
  const sel = $("#jobsel"), cur = S.job ? String(S.job.id) : "";
  sel.replaceChildren(h("option", { value: "" }, "New job"), ...S.jobs.slice(0, 30).map(j => h("option", { value: j.id }, `#${j.id} ${LABEL[j.status] || j.status}, ${j.recipients} recipients`)));
  sel.value = cur;
}

async function doPrint() {
  const rows = payload(), profile = $("#profile").value;
  store.set("profile", profile); setBusy(true); say("");
  let job, note = "", cls = "ok";
  try {
    job = await post("api/jobs", { rows, profile_id: profile, weight_g: defaultWeight(), title: `${rows.length} envelope${rows.length === 1 ? "" : "s"}` });
    try { await post(`api/jobs/${job.id}/reserve`, { auto: $("#auto").checked }); }
    catch (e) { await post(`api/jobs/${job.id}/cancel`).catch(() => {}); throw e; }
  } catch (e) { say(e.message); setBusy(false); replan(); return; }
  S.rows = []; renderRows(); S.plan = null;
  try { await post(`api/jobs/${job.id}/print`, { profile }); note = "Sent to the printer. Scan each envelope once it is out."; }
  catch (e) { note = "Not printed: " + e.message + ". The stamps stay reserved; print again from the job."; cls = "err"; }
  await refreshLedger(); await loadJob(job.id); setBusy(false); say(note, cls);
}

async function loadJob(id) {
  try { S.job = await api(`api/jobs/${id}`); } catch (e) { say(e.message); S.job = null; showPrepare(); return; }
  S.sel = new Set([...S.sel].filter(s => S.job.recipients.some(r => r.seq === s && !["approved", "rejected", "skipped"].includes(r.status))));
  try { history.replaceState(null, "", "?job=" + id); } catch { /* ignore */ }
  $("#prepare").hidden = true; $("#jobview").hidden = false;
  await refreshJobs(); renderJob();
}
function showPrepare() {
  Scanner.stop($("#v")); scanUi(false);
  S.job = null; try { history.replaceState(null, "", location.pathname); } catch { /* ignore */ }
  $("#prepare").hidden = false; $("#jobview").hidden = true; refreshJobs(); renderPlan();
}

const final = j => ["completed", "cancelled", "failed"].includes(j.status);
function statusChip(r, j) {
  if (r.status === "approved") return h("span", { class: "chip done" }, j.mark_on_approve ? "Done, stamp spent" : "Approved");
  if (r.status === "printed") return r.verified_at ? h("span", { class: "chip printed" }, "Scanned") : h("span", { class: "chip" }, "Printed: scan it");
  if (r.status === "rejected") return h("span", { class: "chip bad" }, "Rejected");
  if (r.status === "skipped") return h("span", { class: "chip" }, "Skipped");
  return h("span", { class: "chip" }, "Not printed");
}
function renderJob() {
  const j = S.job; if (!j) return;
  const live = j.recipients.filter(r => ["printed", "approved"].includes(r.status)), seen = live.filter(r => r.verified_at).length;
  $("#jhead").textContent = `Job #${j.id}: ${LABEL[j.status] || j.status}` + (live.length ? `, ${seen} of ${live.length} scanned` : "");
  $("#jbar").style.width = live.length ? `${100 * seen / live.length}%` : "0";
  const tb = $("#jtab tbody"); tb.replaceChildren();
  j.recipients.forEach(r => {
    const open = !["approved", "rejected", "skipped"].includes(r.status);
    const cb = h("input", { type: "checkbox" }); cb.checked = S.sel.has(r.seq); cb.disabled = !open;
    cb.addEventListener("change", () => { cb.checked ? S.sel.add(r.seq) : S.sel.delete(r.seq); renderJobButtons(); });
    tb.append(h("tr", {}, h("td", {}, cb), h("td", {}, String(r.seq + 1)), h("td", {}, r.name_lines[0] || "", h("span", { class: "hint" }, ` ${r.country || ""}`)),
      h("td", { class: "hint", title: r.stamp_sd || "" }, r.stamp_sd ? "..." + r.stamp_sd.slice(-6) : ""), h("td", {}, statusChip(r, j))));
  });
  const who = $("#who"), keep = who.value;
  who.length = 1;
  live.forEach(r => who.add(new Option(`${r.seq + 1}. ${r.name_lines[0] || ""}`, r.seq))); who.value = keep;
  renderJobButtons();
}
function renderJobButtons() {
  const j = S.job; if (!j) return;
  const recs = j.recipients, sel = recs.filter(r => S.sel.has(r.seq)), canPrint = ["ready", "awaiting_approval"].includes(j.status) && !S.busy;
  $("#bPrintRest").disabled = !canPrint || !recs.some(r => r.status === "pending");
  $("#bPrintSel").disabled = !canPrint || !sel.length;
  $("#bApprove").disabled = S.busy || j.status !== "awaiting_approval" || !sel.some(r => r.status === "printed");
  $("#bReject").disabled = !canPrint || !sel.length;
  $("#bSelUnscanned").disabled = !recs.some(r => r.status === "printed" && !r.verified_at);
  $("#bCancel").disabled = S.busy || final(j);
  $("#selall").checked = !!sel.length && sel.length === recs.filter(r => !["approved", "rejected", "skipped"].includes(r.status)).length;
}

async function act(fn, ok) {
  setBusy(true); say("");
  try { await fn(); await refreshLedger(); await loadJob(S.job.id); if (ok) say(ok, "ok"); } catch (e) { say(e.message); await loadJob(S.job.id); }
  setBusy(false);
}
const seqs = () => [...S.sel].sort((a, b) => a - b);
const jobPost = (path, body) => post(`api/jobs/${S.job.id}/${path}`, body);
const printBody = extra => ({ profile: $("#profile").value, ...extra });

// ---- scanning --------------------------------------------------------------------------------------
function scanUi(on) { $("#start").hidden = on; $("#stop").hidden = !on; }
function showResult(cls, title, note) {
  const res = $("#res"); res.className = cls; res.style.display = "block";
  res.replaceChildren(title, ...(note ? [Object.assign(document.createElement("small"), { textContent: note })] : []));
}
async function onScan(hit) {
  const j = S.job; if (!j) return;
  const body = { payload_b64: hit.b64, text: hit.text, approve: $("#spend").checked };
  if ($("#who").value !== "") body.seq = +$("#who").value;
  try {
    const out = await post(`api/jobs/${j.id}/verify`, body);
    const who = out.name ? `${out.seq + 1}. ${out.name}` : "";
    let title = { match: out.approved ? "Match, stamp spent" : "Match", mismatch: "Wrong stamp", unknown: "Unknown stamp" }[out.result] + (who ? `: ${who}` : "");
    let note = out.reason || out.approve_error || (out.result === "unknown" ? (out.known_stamp ? "A stamp of the ledger, but not of this job." : "Not a stamp this job knows.") : out.first_scan === false ? "Scanned before." : "");
    if (out.found) note += ` Belongs to ${out.found.seq + 1}. ${out.found.name}.`;
    if (out.job_status === "completed") note += " Job complete.";
    showResult(out.result, title, note.trim());
    await refreshLedger(); await loadJob(j.id);
  } catch (e) { showResult("unknown", e.message); }
}
async function startCamera() {
  try {
    say(""); await Scanner.start($("#v"), onScan, e => { scanUi(false); say(e.message || "The camera stopped."); });
    scanUi(true);
  } catch (e) { scanUi(false); say(e.message); }
}
async function scanPhoto(file) {
  if (!file) return;
  try {
    say("Reading photo...", "hint"); const hit = await Scanner.fromPhoto(file);
    if (!hit) { say("No Data Matrix found in that photo."); return; }
    say(""); await onScan(hit);
  } catch (e) { say(e.message); }
  $("#file").value = "";
}

// ---- wiring ------------------------------------------------------------------------------------------
$("#fAddr").onchange = e => e.target.files[0] && loadAddresses(e.target.files[0]).then(() => { e.target.value = ""; });
$("#fStamps").onchange = e => e.target.files[0] && loadStamps(e.target.files[0]).then(() => { e.target.value = ""; });
$("#memBtn").onclick = openMemory; $("#memq").oninput = renderMemory; $("#memAdd").onclick = addFromMemory;
$("#auto").onchange = replan; $("#jobw").onchange = () => { renderRows(); replan(); };
$("#profile").onchange = () => { store.set("profile", $("#profile").value); renderPlan(); };
$("#go").onclick = doPrint;
$("#jobsel").onchange = e => e.target.value ? loadJob(+e.target.value) : showPrepare();
$("#bNew").onclick = showPrepare;
$("#bPrintRest").onclick = () => act(() => jobPost("print", printBody()), "Sent to the printer.");
$("#bPrintSel").onclick = () => act(() => jobPost("print", printBody({ seqs: seqs() })), "Sent to the printer.");
$("#bApprove").onclick = () => act(() => jobPost("approve", { seqs: seqs() }), "Approved: those stamps are spent.");
$("#bReject").onclick = () => confirm(`Reject ${S.sel.size} envelope(s)?`) && act(() => jobPost("reject", { seqs: seqs(), stamp: $("#rejstamp").value }), "Rejected.");
$("#bCancel").onclick = () => confirm("Cancel this job? Stamps that are not spent go back to the pool.") && act(() => jobPost("cancel"), "Job cancelled.");
$("#bSelUnscanned").onclick = () => { S.sel = new Set(S.job.recipients.filter(r => r.status === "printed" && !r.verified_at).map(r => r.seq)); renderJob(); };
$("#selall").onchange = e => { S.sel = e.target.checked ? new Set(S.job.recipients.filter(r => !["approved", "rejected", "skipped"].includes(r.status)).map(r => r.seq)) : new Set(); renderJob(); };
$("#start").onclick = startCamera; $("#stop").onclick = () => { Scanner.stop($("#v")); scanUi(false); };
$("#who").onchange = () => Scanner.forget();
$("#file").onchange = e => scanPhoto(e.target.files[0]);

(async () => {
  const saved = store.get("layout"); if (saved) $("#layout").value = saved;
  api("api/status").then(s => { if (s.parser !== "ready") $("#status").textContent = "Address parser: " + s.parser; }).catch(() => {});
  await Promise.all([refreshLedger(), loadProfiles(), refreshJobs()]);
  const id = new URLSearchParams(location.search).get("job");
  if (id) await loadJob(+id); else showPrepare();
})();
