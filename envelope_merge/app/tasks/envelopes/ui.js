"use strict";
// Envelopes task: recipients (CSV or remembered people), stamps (upload, pairing with countries), print, then the job view
// where each printed envelope is confirmed by scanning its Data Matrix (a match spends the stamp).
(() => {
  const HTML = `
<div class="row"><select id="jobsel" aria-label="Job"></select><span class="hint" id="printinfo"></span></div>
<div id="prepare">
  <section>
    <h2>1. Recipients</h2>
    <div class="row">
      <label class="btn">Upload addresses CSV<input id="fAddr" type="file" accept=".csv,.txt" hidden></label>
      <select id="layout" title="Address layout"><option value="builtin">built-in rules</option><option value="opencage">OpenCage templates</option></select>
      <input id="omit" size="8" placeholder="No country line for" title="Country codes that get no country line, e.g. FR">
      <button id="memBtn">Add from memory</button>
      <span class="hint" id="recsum"></span>
    </div>
    <div id="mem" hidden>
      <input id="memq" placeholder="Search remembered people" style="width:100%">
      <div id="memlist"></div>
      <button id="memAdd">Add selected</button>
    </div>
    <table id="rtab" hidden><thead><tr><th>Mail</th><th>#</th><th>Address (first line is the name)</th><th>Country</th><th>g</th><th>Stamp</th><th>History</th><th></th></tr></thead><tbody></tbody></table>
    <div id="prevbox" hidden><img id="pimg" alt=""><div id="pmsg" class="hint"></div></div>
  </section>
  <section>
    <h2>2. Stamps</h2>
    <div class="row">
      <label class="btn">Upload stamps PDF<input id="fStamps" type="file" accept=".pdf" hidden></label>
      <label><input type="checkbox" id="auto"> Any suitable stamp, ignore country pairing</label>
      <label>Default weight <select id="jobw"><option>20</option><option>50</option><option>100</option><option>250</option><option>500</option><option>1000</option><option>2000</option></select> g</label>
    </div>
    <div id="ledger" class="hint"></div>
    <div class="map">
      <div><div class="cards" id="designs"></div><div id="expwarn" class="hint"></div></div>
      <div><div class="boxes" id="countries"></div><div class="hint">Drag a design onto a country (or click a design, then a country). Pairings are remembered.</div></div>
    </div>
    <div id="planmsg" class="row"></div>
  </section>
  <section>
    <h2>3. Print</h2>
    <div class="row"><button id="go" class="primary" disabled>Print</button><span class="hint" id="goinfo"></span></div>
    <div class="hint">Printing reserves the stamps. They are spent when an envelope is scanned (or approved by hand).</div>
  </section>
</div>
<div id="jobview" hidden>
  <section>
    <h2 id="jhead"></h2>
    <div class="prog"><i id="jbar" style="width:0"></i></div>
    <div class="row">
      <button id="bPrintRest">Print remaining</button>
      <button id="bPrintSel">Print selected</button>
      <button id="bSelUnscanned">Select unscanned</button>
      <button id="bApprove">Approve selected</button>
      <button id="bReject">Reject selected</button>
      <select id="rejstamp" title="What happens to the stamp of a rejected, printed envelope"><option value="release">stamp back to pool</option><option value="spoiled">stamp spoiled</option></select>
      <button id="bCancel">Cancel job</button>
      <button id="bNew">New job</button>
    </div>
    <table id="jtab"><thead><tr><th><input type="checkbox" id="selall" title="Select all"></th><th>#</th><th>Recipient</th><th>Stamp</th><th>Status</th></tr></thead><tbody></tbody></table>
  </section>
  <section id="scan">
    <h2>Scan printed envelopes</h2>
    <div class="row">
      <select id="who"><option value="">Any envelope (look up)</option></select>
      <label><input type="checkbox" id="spend" checked> Spend the stamp when it matches</label>
    </div>
    <video id="v" playsinline muted></video>
    <div class="row">
      <button id="start" class="primary">Start camera</button><button id="stop" hidden>Stop</button>
      <label class="btn">or a photo<input id="file" type="file" accept="image/*" capture="environment" hidden></label>
    </div>
    <div id="res"></div>
  </section>
</div>`;

  const S = { rows: [], names: {}, ledger: { batches: [], stamps: [], expiring: [] }, plan: null, planOf: new Map(), jobs: [], job: null, sel: new Set(),
              people: null, memSel: new Set(), busy: false, selDesign: null, mounted: false };
  const LABEL = { draft: "draft", ready: "ready to print", printing: "printing", awaiting_approval: "printed, waiting for scans", completed: "complete", cancelled: "cancelled", failed: "failed" };
  const OPEN = r => !["approved", "rejected", "skipped"].includes(r.status);
  const defaultWeight = () => +$("#jobw").value || 20;
  const printBody = extra => App.printBody(extra);
  const hasPrinter = () => !!$("#psel").value;
  function setBusy(on) { S.busy = on; renderPlan(); renderJob(); }

  // ---- recipients ------------------------------------------------------------------------------
  const mkRow = r => ({ lines: r.lines, country: r.country || "", source: r.source || "", base: r.base || [...r.lines], review: r.review || [], weight: "", skip: false, hist: r.hist || null, pid: r.pid || null });
  const mail = () => S.rows.filter(r => !r.skip);
  const payload = () => mail().map(r => ({ lines: r.lines.filter(l => l.trim()), country: r.country, weight: +r.weight || defaultWeight(), source: r.source, base: r.base }));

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
  function stampCell(r) {
    if (r.skip || !S.plan) return "";
    const p = S.planOf.get(r);
    return p ? h("span", { class: "chips", title: p.sd }, `...${p.sd.slice(-6)} (${p.weight} g)`) : h("span", { class: "need" }, "needs stamp");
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
      const cb = h("input", { type: "checkbox", title: "Include in the job" }); cb.checked = !r.skip;
      cb.addEventListener("change", () => { r.skip = !cb.checked; renderRows(); replan(); });
      tb.append(h("tr", {}, h("td", {}, cb), h("td", { style: "cursor:pointer", title: "Preview this envelope", onclick: () => preview(r) }, String(i + 1)), h("td", {}, ta), h("td", {}, cc), h("td", {}, wt),
        h("td", {}, stampCell(r)), h("td", {}, histCell(r)),
        h("td", {}, h("button", { title: "Remove", onclick: () => { S.rows.splice(i, 1); renderRows(); replan(); } }, "x"))));
    });
    $("#rtab").hidden = !S.rows.length;
    const n = mail().length;
    $("#recsum").textContent = S.rows.length ? `${n} to mail` + (n < S.rows.length ? `, ${S.rows.length - n} skipped` : "") : "";
  }
  async function preview(r) {
    const box = $("#prevbox"), msg = $("#pmsg"), img = $("#pimg"); box.hidden = false; img.hidden = true; msg.className = "hint"; msg.textContent = "Rendering...";
    try {
      const res = await raw("api/preview", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ lines: r.lines.filter(l => l.trim()), country: r.country, weight: +r.weight || defaultWeight(), auto: $("#auto").checked, template: App.state.tpl }) });
      img.src = URL.createObjectURL(await res.blob()); img.hidden = false; msg.textContent = "Landscape template; the rotation set in the menu is applied when printing.";
    } catch (e) { msg.className = "hint err"; msg.textContent = e.message; }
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

  // ---- stamps, pairing and the plan ---------------------------------------------------------------------
  async function refreshLedger() {
    try { S.ledger = await api("api/ledger"); } catch (e) { say(e.message); }
    renderStamps(); replan();
  }
  async function loadStamps(file) {
    try {
      say(""); S.ledger = await api("api/stamps", { method: "POST", body: form({ file }) });
      const r = S.ledger; renderStamps(); replan();
      say(r.batch ? `${r.new} new stamps added (${r.seen} already known).` : `Nothing new: all ${r.seen} stamps were already known.`, "ok");
    } catch (e) { say(e.message); }
  }
  function renderStamps() {
    const free = S.ledger.stamps.filter(s => s.status === "available" && !s.reserved_job_id), held = S.ledger.stamps.filter(s => s.status === "available" && s.reserved_job_id);
    const byW = {}; free.forEach(s => { byW[s.weight] = (byW[s.weight] || 0) + 1; });
    let t = `${free.length} stamps free` + (free.length ? ` (${Object.entries(byW).sort((a, b) => a[0] - b[0]).map(([w, n]) => `${w} g x${n}`).join(", ")})` : "");
    if (held.length) t += `, ${held.length} reserved by jobs`;
    $("#ledger").textContent = t;
    const ex = S.ledger.expiring; $("#expwarn").className = "hint" + (ex.length ? " need" : "");
    $("#expwarn").textContent = ex.length ? `${ex.length} unused stamp(s) expire by ${ex[ex.length - 1].validity}` : "";
    renderDesigns(); renderCountries();
  }
  const dKey = (b, a) => `${b}-${a}`;
  const pairedFor = code => { const out = []; for (const b of S.ledger.batches) for (const d of b.designs) if (d.countries.includes(code)) out.push({ b, d }); return out; };
  function renderDesigns() {
    const box = $("#designs"); box.replaceChildren();
    const planned = {}; S.planOf.forEach(p => { if (p) { const k = dKey(p.batch_id, p.art_id); planned[k] = (planned[k] || 0) + 1; } });
    for (const b of S.ledger.batches) {
      const cards = h("div", { class: "cards" });
      for (const d of b.designs) {
        const spare = d.available - (planned[dKey(b.id, d.art)] || 0), sel = S.selDesign && S.selDesign.batch === b.id && S.selDesign.art === d.art;
        cards.append(h("div", { class: "card" + (sel ? " sel" : ""), draggable: "true",
          ondragstart: e => { e.dataTransfer.setData("text/plain", `${b.id}:${d.art}`); e.dataTransfer.effectAllowed = "copy"; },
          onclick: () => { S.selDesign = sel ? null : { batch: b.id, art: d.art }; renderDesigns(); } },
          h("img", { src: `api/stamp/art/${b.id}/${d.art}.png`, alt: `design ${d.art}` }),
          h("small", {}, `${d.available} available` + (d.used || d.spoiled ? ` (${d.used} used${d.spoiled ? `, ${d.spoiled} spoiled` : ""})` : "")),
          h("small", { class: "chips" }, Object.entries(d.weights).map(([w, n]) => `${n}x ${w} g`).join(", ")),
          h("small", { class: "chips" }, d.countries.length ? d.countries.join(", ") : "not assigned"),
          S.rows.length && d.available ? h("small", { class: "chips" }, `${spare} spare after this job`) : ""));
      }
      const label = h("input", { class: "blabel", value: b.label, title: "Rename this batch",
        onchange: async e => { try { S.ledger = await post(`api/batches/${b.id}`, { label: e.target.value }); renderStamps(); } catch (err) { say(err.message); } } });
      box.append(h("div", { class: "batch" }, h("div", { class: "bhead" }, label, h("span", { class: "chips" }, `${b.available} available`)), cards));
    }
    if (!S.ledger.batches.length) box.append(h("div", { class: "hint" }, "Upload a stamps PDF."));
  }
  function renderCountries() {
    const box = $("#countries"); box.replaceChildren();
    const need = {}, got = {};
    mail().forEach(r => { const c = r.country || ""; need[c] = (need[c] || 0) + 1; if (S.planOf.get(r)) got[c] = (got[c] || 0) + 1; });
    for (const [code, count] of Object.entries(need).sort()) {
      const have = got[code] || 0, paired = pairedFor(code);
      const el = h("div", { class: "box" + (have === count ? " full" : (paired.length || $("#auto").checked) ? " short" : ""),
        ondragover: e => { if (code) { e.preventDefault(); el.classList.add("over"); } }, ondragleave: () => el.classList.remove("over"),
        ondrop: e => { e.preventDefault(); const [bid, aid] = e.dataTransfer.getData("text/plain").split(":").map(Number); if (bid) pair(code, bid, aid, true); },
        onclick: () => { if (S.selDesign && code) pair(code, S.selDesign.batch, S.selDesign.art, true); } },
        h("b", {}, code || "(no country)"), h("div", { class: "nm" }, `${S.names[code] || ""} ${count} address${count > 1 ? "es" : ""}`));
      const minis = h("div", { class: "minis" });
      for (const { b, d } of paired) minis.append(h("span", { title: b.label }, h("img", { src: `api/stamp/art/${b.id}/${d.art}.png` }), h("small", { class: "bt" }, `B${b.id}`),
        h("button", { title: "Unassign", onclick: ev => { ev.stopPropagation(); pair(code, b.id, d.art, false); } }, "x")));
      el.append(minis);
      el.append(have < count ? h("div", { class: "need" }, `needs ${count - have} more stamp${count - have > 1 ? "s" : ""}` + (paired.length ? "" : " (drop a design here)")) : h("div", { class: "hint" }, `${have} of ${count} stamped`));
      box.append(el);
    }
  }
  async function pair(country, batch, art, on) {
    try { S.ledger = await post("api/pair", { country, batch, art, on }); S.selDesign = null; renderStamps(); replan(); } catch (e) { say(e.message); }
  }

  let planTimer = 0;
  function replan() {
    clearTimeout(planTimer);
    planTimer = setTimeout(async () => {
      const rows = payload();
      if (!rows.length) { S.plan = null; S.planOf = new Map(); renderRows(); renderDesigns(); renderCountries(); renderPlan(); return; }
      try {
        const { plan } = await post("api/plan", { rows, auto: $("#auto").checked });
        const list = mail(); S.planOf = new Map(list.map((r, i) => [r, plan[i]]));
        S.plan = { found: plan.filter(Boolean).length, total: rows.length, missing: rows.filter((r, i) => !plan[i]).map(r => `${r.lines[0] || "?"} (${r.country || "?"}, ${r.weight} g)`) };
      } catch (e) { S.plan = null; S.planOf = new Map(); say(e.message); }
      renderRows(); renderDesigns(); renderCountries(); renderPlan();
    }, 200);
  }
  function renderPlan() {
    if (!S.mounted) return;
    const p = S.plan, box = $("#planmsg"); box.replaceChildren();
    if (p) {
      if (!p.missing.length) box.append(h("span", { class: "ok" }, `Stamps found for all ${p.total}.`));
      else box.append(h("span", { class: "err" }, `Stamps for ${p.found} of ${p.total}. Missing: ${p.missing.slice(0, 6).join(", ")}${p.missing.length > 6 ? ` and ${p.missing.length - 6} more` : ""}. `),
        h("span", { class: "hint" }, $("#auto").checked ? "Upload more stamps, or untick Mail for those." : "Upload more stamps, drop a design on the country, or tick \"any suitable stamp\"."));
    }
    const prof = App.profile(), pr = App.state.printers.find(x => x.id === $("#psel").value);
    $("#printinfo").textContent = hasPrinter() ? `Printing with profile "${prof ? prof.name : "(unsaved)"}" on ${pr ? pr.name : "the chosen printer"}. Change it in the menu.` : "No printer chosen: open the menu (top left) and pick one.";
    $("#goinfo").textContent = hasPrinter() ? "" : "Choose a printer in the menu first.";
    const go = $("#go");
    go.disabled = S.busy || !p || p.missing.length > 0 || !hasPrinter();
    go.textContent = p ? `Print ${p.total} envelope${p.total === 1 ? "" : "s"}` : "Print";
  }

  // ---- jobs ---------------------------------------------------------------------------------------
  async function refreshJobs() {
    try { S.jobs = await api("api/jobs"); } catch { S.jobs = []; }
    const sel = $("#jobsel"), cur = S.job ? String(S.job.id) : "";
    sel.replaceChildren(h("option", { value: "" }, "New job"), ...S.jobs.slice(0, 30).map(j => h("option", { value: j.id }, `#${j.id} ${LABEL[j.status] || j.status}, ${j.recipients} recipients`)));
    sel.value = cur;
  }
  async function doPrint() {
    const rows = payload();
    setBusy(true); say("");
    let job, note = "", cls = "ok";
    try {
      job = await post("api/jobs", { rows, profile_id: App.state.pid, weight_g: defaultWeight(), title: `${rows.length} envelope${rows.length === 1 ? "" : "s"}` });
      try { await post(`api/jobs/${job.id}/reserve`, { auto: $("#auto").checked }); }
      catch (e) { await post(`api/jobs/${job.id}/cancel`).catch(() => {}); throw e; }
    } catch (e) { say(e.message); setBusy(false); replan(); return; }
    S.rows = []; renderRows(); S.plan = null; S.planOf = new Map();
    try { await post(`api/jobs/${job.id}/print`, printBody()); note = "Sent to the printer. Scan each envelope once it is out."; }
    catch (e) { note = "Not printed: " + e.message + ". The stamps stay reserved; print again from the job."; cls = "err"; }
    await refreshLedger(); await loadJob(job.id); setBusy(false); say(note, cls);
  }
  async function loadJob(id) {
    try { S.job = await api(`api/jobs/${id}`); } catch (e) { say(e.message); S.job = null; showPrepare(); return; }
    S.sel = new Set([...S.sel].filter(s => S.job.recipients.some(r => r.seq === s && OPEN(r))));
    App.setQuery({ job: id });
    $("#prepare").hidden = true; $("#jobview").hidden = false;
    await refreshJobs(); renderJob();
  }
  function showPrepare() {
    Scanner.stop($("#v")); scanUi(false);
    S.job = null; App.setQuery({});
    $("#prepare").hidden = false; $("#jobview").hidden = true; refreshJobs(); renderPlan(); renderStamps();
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
    const j = S.job; if (!j || !S.mounted) return;
    const live = j.recipients.filter(r => ["printed", "approved"].includes(r.status)), seen = live.filter(r => r.verified_at).length;
    $("#jhead").textContent = `Job #${j.id}: ${LABEL[j.status] || j.status}` + (live.length ? `, ${seen} of ${live.length} scanned` : "");
    $("#jbar").style.width = live.length ? `${100 * seen / live.length}%` : "0";
    const tb = $("#jtab tbody"); tb.replaceChildren();
    j.recipients.forEach(r => {
      const cb = h("input", { type: "checkbox" }); cb.checked = S.sel.has(r.seq); cb.disabled = !OPEN(r);
      cb.addEventListener("change", () => { cb.checked ? S.sel.add(r.seq) : S.sel.delete(r.seq); renderJobButtons(); });
      tb.append(h("tr", {}, h("td", {}, cb), h("td", {}, String(r.seq + 1)), h("td", {}, r.name_lines[0] || "", h("span", { class: "hint" }, ` ${r.country || ""}`)),
        h("td", { class: "hint", title: r.stamp_sd || "" }, r.stamp_sd ? "..." + r.stamp_sd.slice(-6) : ""), h("td", {}, statusChip(r, j))));
    });
    const who = $("#who"), keep = who.value; who.length = 1;
    live.forEach(r => who.add(new Option(`${r.seq + 1}. ${r.name_lines[0] || ""}`, r.seq))); who.value = keep;
    renderJobButtons();
  }
  function renderJobButtons() {
    const j = S.job; if (!j) return;
    const recs = j.recipients, sel = recs.filter(r => S.sel.has(r.seq)), canPrint = ["ready", "awaiting_approval"].includes(j.status) && !S.busy && hasPrinter();
    $("#bPrintRest").disabled = !canPrint || !recs.some(r => r.status === "pending");
    $("#bPrintSel").disabled = !canPrint || !sel.length;
    $("#bApprove").disabled = S.busy || j.status !== "awaiting_approval" || !sel.some(r => r.status === "printed");
    $("#bReject").disabled = S.busy || !["ready", "awaiting_approval"].includes(j.status) || !sel.length;
    $("#bSelUnscanned").disabled = !recs.some(r => r.status === "printed" && !r.verified_at);
    $("#bCancel").disabled = S.busy || final(j);
    $("#selall").checked = !!sel.length && sel.length === recs.filter(OPEN).length;
  }
  async function act(fn, ok) {
    setBusy(true); say("");
    try { await fn(); await refreshLedger(); await loadJob(S.job.id); if (ok) say(ok, "ok"); } catch (e) { say(e.message); await loadJob(S.job.id); }
    setBusy(false);
  }
  const seqs = () => [...S.sel].sort((a, b) => a - b);
  const jobPost = (path, body) => post(`api/jobs/${S.job.id}/${path}`, body);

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
      const title = { match: out.approved ? "Match, stamp spent" : "Match", mismatch: "Wrong stamp", unknown: "Unknown stamp" }[out.result] + (who ? `: ${who}` : "");
      let note = out.reason || out.approve_error || (out.result === "unknown" ? (out.known_stamp ? "A stamp of the ledger, but not of this job." : "Not a stamp this job knows.") : out.first_scan === false ? "Scanned before." : "");
      if (out.found) note += ` Belongs to ${out.found.seq + 1}. ${out.found.name}.`;
      if (out.job_status === "completed") note += " Job complete.";
      showResult(out.result, title, note.trim());
      await refreshLedger(); await loadJob(j.id);
    } catch (e) { showResult("unknown", e.message); }
  }
  async function startCamera() {
    try { say(""); await Scanner.start($("#v"), onScan, e => { scanUi(false); say(e.message || "The camera stopped."); }); scanUi(true); }
    catch (e) { scanUi(false); say(e.message); }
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

  // ---- mount -------------------------------------------------------------------------------------------
  function wire() {
    $("#fAddr").onchange = e => e.target.files[0] && loadAddresses(e.target.files[0]).then(() => { e.target.value = ""; });
    $("#fStamps").onchange = e => e.target.files[0] && loadStamps(e.target.files[0]).then(() => { e.target.value = ""; });
    $("#memBtn").onclick = openMemory; $("#memq").oninput = renderMemory; $("#memAdd").onclick = addFromMemory;
    $("#auto").onchange = replan; $("#jobw").onchange = () => { renderRows(); replan(); };
    $("#go").onclick = doPrint;
    $("#jobsel").onchange = e => e.target.value ? loadJob(+e.target.value) : showPrepare();
    $("#bNew").onclick = showPrepare;
    $("#bPrintRest").onclick = () => act(() => jobPost("print", printBody()), "Sent to the printer.");
    $("#bPrintSel").onclick = () => act(() => jobPost("print", printBody({ seqs: seqs() })), "Sent to the printer.");
    $("#bApprove").onclick = () => act(() => jobPost("approve", { seqs: seqs() }), "Approved: those stamps are spent.");
    $("#bReject").onclick = () => confirm(`Reject ${S.sel.size} envelope(s)?`) && act(() => jobPost("reject", { seqs: seqs(), stamp: $("#rejstamp").value }), "Rejected.");
    $("#bCancel").onclick = () => confirm("Cancel this job? Stamps that are not spent go back to the pool.") && act(() => jobPost("cancel"), "Job cancelled.");
    $("#bSelUnscanned").onclick = () => { S.sel = new Set(S.job.recipients.filter(r => r.status === "printed" && !r.verified_at).map(r => r.seq)); renderJob(); };
    $("#selall").onchange = e => { S.sel = e.target.checked ? new Set(S.job.recipients.filter(OPEN).map(r => r.seq)) : new Set(); renderJob(); };
    $("#start").onclick = startCamera; $("#stop").onclick = () => { Scanner.stop($("#v")); scanUi(false); };
    $("#who").onchange = () => Scanner.forget();
    $("#file").onchange = e => scanPhoto(e.target.files[0]);
  }
  async function mount(root) {
    root.innerHTML = HTML; S.mounted = true; wire();
    const saved = store.get("layout"); if (saved) $("#layout").value = saved;
    renderRows(); renderPlan();
    await Promise.all([refreshLedger(), refreshJobs()]);
    const id = S.job ? S.job.id : new URLSearchParams(location.search).get("job");
    if (id) await loadJob(+id); else showPrepare();
  }
  function unmount() { Scanner.stop($("#v")); S.mounted = false; }

  document.addEventListener("app:setup", () => { if (S.mounted) { renderPlan(); renderJobButtons(); } });
  App.registerTask({ id: "envelopes", mount, unmount, debug: { S, onScan, loadJob } });
})();
