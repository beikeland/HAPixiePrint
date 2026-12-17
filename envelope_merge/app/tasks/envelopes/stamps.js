"use strict";
// Prepare tab, part 2: stamps. Upload, what is really free (stamps held by unfinished jobs are shown as held, not available),
// pairing designs with countries by drag and drop, why an address has no stamp, stamps held by old jobs (open or release them),
// the stamp ledger, and the plan that decides whether the job can be printed.
(() => {
  const S = E.S;
  const html = `
  <section>
    <h2>2. Stamps</h2>
    <div class="row">
      <label class="btn">Upload stamps PDF<input id="fStamps" type="file" accept=".pdf" hidden></label>
      <label><input type="checkbox" id="auto"> Any suitable stamp, ignore country pairing</label>
      <label>Default weight <select id="jobw"><option>20</option><option>50</option><option>100</option><option>250</option><option>500</option><option>1000</option><option>2000</option></select> g</label>
    </div>
    <div id="ledger" class="hint"></div>
    <div id="held"></div>
    <div class="map">
      <div><div class="cards" id="designs"></div><div id="expwarn" class="hint"></div></div>
      <div><div class="boxes" id="countries"></div><div class="hint">Drag a design onto a country (or click a design, then a country). Pairings are remembered.</div></div>
    </div>
    <div id="planmsg" class="row"></div>
    <details id="ltwrap"><summary class="hint" id="ltsum">Stamp ledger</summary>
      <table id="ltbl"><thead><tr><th>Stamp (SD)</th><th>Batch</th><th>Design</th><th>Max g</th><th>Valid until</th><th>Status</th><th>Held by</th><th>Used for</th></tr></thead><tbody></tbody></table></details>
  </section>
  <section>
    <h2>3. Print</h2>
    <div class="row"><button id="go" class="primary" disabled>Print</button><button id="dl" disabled title="The envelopes as a PDF to print elsewhere. They count as printed, exactly as if sent to the printer.">Download PDF</button><span class="hint" id="goinfo"></span></div>
    <div class="hint">Printing (or downloading the PDF) reserves the stamps. They are spent when an envelope is scanned, or approved by hand.</div>
  </section>`;

  // recipients of the open job that wait for a stamp (after a partial print), and the plan for them: stamp or null, by recipient number
  const waitingOf = j => j && ["ready", "awaiting_approval"].includes(j.status) ? j.recipients.filter(r => r.status === "pending" && !r.stamp_sd) : [];
  let waitPlan = null, waitSig = "";
  const isFree = s => s.status === "available" && !s.reserved_job_id;
  const isHeld = s => s.status === "available" && s.reserved_job_id;
  const inDesign = (b, a) => S.ledger.stamps.filter(s => s.batch_id === b && s.art_id === a);
  const dKey = (b, a) => `${b}-${a}`;
  const pairedFor = code => { const out = []; for (const b of S.ledger.batches) for (const d of b.designs) if (d.countries.includes(code)) out.push({ b, d }); return out; };
  const byWeight = list => Object.entries(list.reduce((m, s) => (m[s.weight] = (m[s.weight] || 0) + 1, m), {})).sort((a, b) => a[0] - b[0]).map(([w, n]) => `${n}x ${w} g`).join(", ");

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
    if (!S.mounted) return;
    const free = S.ledger.stamps.filter(isFree), held = S.ledger.stamps.filter(isHeld);
    $("#ledger").textContent = `${free.length} stamps free` + (free.length ? ` (${byWeight(free)})` : "") + (held.length ? `, ${held.length} held by unfinished jobs` : "");
    const ex = S.ledger.expiring; $("#expwarn").className = "hint" + (ex.length ? " need" : "");
    $("#expwarn").textContent = ex.length ? `${ex.length} unused stamp(s) expire by ${ex[ex.length - 1].validity}` : "";
    const sig = (S.job ? S.job.id : "") + "|" + waitingOf(S.job).map(r => r.seq).join(",");
    if (sig !== waitSig) { waitSig = sig; waitPlan = null; replan(); }
    renderHeld(); renderDesigns(); renderCountries(); renderLedgerTable();
  }

  // stamps held by jobs that never finished: open the job, or release the stamps of one that printed nothing
  function renderHeld() {
    const box = $("#held"); box.replaceChildren();
    const by = {}; S.ledger.stamps.filter(isHeld).forEach(s => { by[s.reserved_job_id] = (by[s.reserved_job_id] || 0) + 1; });
    const ids = Object.keys(by).map(Number); if (!ids.length) return;
    box.append(h("div", { class: "hint" }, "Held by unfinished jobs (not free for a new job):"));
    ids.forEach(id => {
      const j = S.jobs.find(x => x.id === id), n = by[id];
      const row = h("div", { class: "row" }, `Job #${id} (${j ? E.LABEL[j.status] || j.status : "unknown"}): ${n} stamp${n > 1 ? "s" : ""}`, h("button", { onclick: () => E.openJob(id) }, "Open"));
      if (!j || ["draft", "ready"].includes(j.status)) row.append(h("button", { onclick: () => E.release(id) }, "Release stamps"));
      box.append(row);
    });
  }

  function renderDesigns() {
    const box = $("#designs"); box.replaceChildren();
    const planned = {}; S.planOf.forEach(p => { if (p) { const k = dKey(p.batch_id, p.art_id); planned[k] = (planned[k] || 0) + 1; } });
    for (const b of S.ledger.batches) {
      const cards = h("div", { class: "cards" });
      for (const d of b.designs) {
        const all = inDesign(b.id, d.art), free = all.filter(isFree), held = all.filter(isHeld).length;
        const spare = free.length - (planned[dKey(b.id, d.art)] || 0), sel = S.selDesign && S.selDesign.batch === b.id && S.selDesign.art === d.art;
        cards.append(h("div", { class: "card" + (sel ? " sel" : ""), draggable: "true",
          ondragstart: e => { e.dataTransfer.setData("text/plain", `${b.id}:${d.art}`); e.dataTransfer.effectAllowed = "copy"; },
          onclick: () => { S.selDesign = sel ? null : { batch: b.id, art: d.art }; renderDesigns(); } },
          h("img", { src: `api/stamp/art/${b.id}/${d.art}.png`, alt: `design ${d.art}` }),
          h("small", {}, `${free.length} free` + (held ? `, ${held} held by jobs` : "") + (d.used || d.spoiled ? ` (${d.used} used${d.spoiled ? `, ${d.spoiled} spoiled` : ""})` : "")),
          h("small", { class: "chips" }, free.length ? byWeight(free) : "none free"),
          h("small", { class: "chips" }, d.countries.length ? d.countries.join(", ") : "not assigned"),
          S.rows.length && free.length ? h("small", { class: "chips" }, `${spare} spare after this job`) : ""));
      }
      const label = h("input", { class: "blabel", value: b.label, title: "Rename this batch",
        onchange: async e => { try { S.ledger = await post(`api/batches/${b.id}`, { label: e.target.value }); renderStamps(); } catch (err) { say(err.message); } } });
      const bfree = S.ledger.stamps.filter(s => s.batch_id === b.id && isFree(s)).length;
      box.append(h("div", { class: "batch" }, h("div", { class: "bhead" }, label, h("span", { class: "chips" }, `${bfree} free`)), cards));
    }
    if (!S.ledger.batches.length) box.append(h("div", { class: "hint" }, "Upload a stamps PDF."));
  }

  /** Why an address of this country (needing `need` g) got no stamp. */
  function whyShort(code, need, others = "other addresses") {
    const auto = $("#auto").checked, paired = pairedFor(code), scope = auto ? "any design" : "the paired design(s)";
    if (!auto && !paired.length) return "no design is paired with this country: drop one here, or tick \"any suitable stamp\"";
    const avail = S.ledger.stamps.filter(s => s.status === "available" && (auto || paired.some(({ b, d }) => s.batch_id === b.id && s.art_id === d.art)));
    const free = avail.filter(isFree), fit = free.filter(s => s.weight >= need);
    if (fit.length) return `${fit.length} free stamp${fit.length > 1 ? "s" : ""} of ${scope}, taken by ${others}`;
    const heldFit = avail.filter(s => s.reserved_job_id && s.weight >= need);
    if (heldFit.length) { const ids = [...new Set(heldFit.map(s => "#" + s.reserved_job_id))]; return `the stamps of ${scope} are held by unfinished job${ids.length > 1 ? "s" : ""} ${ids.join(", ")} (see "Held by unfinished jobs")`; }
    if (free.length) return `the free stamps of ${scope} cover at most ${Math.max(...free.map(s => s.weight))} g, this needs ${need} g`;
    return `${scope} have no unused stamps left`;
  }
  /** One country's box: how many addresses need a stamp, the designs paired with it (drop one to pair), and why any is short. */
  function countryBox(code, count, have, noun, why, done = "stamped") {
    const paired = pairedFor(code);
    const el = h("div", { class: "box" + (have === count ? " full" : (paired.length || $("#auto").checked) ? " short" : ""),
      ondragover: e => { if (code) { e.preventDefault(); el.classList.add("over"); } }, ondragleave: () => el.classList.remove("over"),
      ondrop: e => { e.preventDefault(); const [bid, aid] = e.dataTransfer.getData("text/plain").split(":").map(Number); if (bid) pair(code, bid, aid, true); },
      onclick: () => { if (S.selDesign && code) pair(code, S.selDesign.batch, S.selDesign.art, true); } },
      h("b", {}, code || "(no country)"), h("div", { class: "nm" }, `${S.names[code] || ""} ${count} ${noun}`));
    const minis = h("div", { class: "minis" });
    for (const { b, d } of paired) minis.append(h("span", { title: b.label }, h("img", { src: `api/stamp/art/${b.id}/${d.art}.png` }), h("small", { class: "bt" }, `B${b.id}`),
      h("button", { title: "Unassign", onclick: ev => { ev.stopPropagation(); pair(code, b.id, d.art, false); } }, "x")));
    el.append(minis);
    if (have < count) el.append(have ? h("div", { class: "hint" }, `${have} of ${count} ${done}`) : "", h("div", { class: "need" }, `needs ${count - have} more stamp${count - have > 1 ? "s" : ""}`), why ? h("div", { class: "hint" }, "Why: " + why()) : "");
    else el.append(h("div", { class: "hint" }, `${have} of ${count} ${done}`));
    return el;
  }
  function renderCountries() {
    const box = $("#countries"); box.replaceChildren();
    const need = {}, got = {};
    E.mail().forEach(r => { const c = r.country || ""; need[c] = (need[c] || 0) + 1; if (S.planOf.get(r)) got[c] = (got[c] || 0) + 1; });
    for (const [code, count] of Object.entries(need).sort()) {
      const missing = E.mail().filter(r => (r.country || "") === code && !S.planOf.get(r));
      box.append(countryBox(code, count, got[code] || 0, `address${count > 1 ? "es" : ""}`, S.plan && missing.length ? () => whyShort(code, Math.max(...missing.map(r => +r.weight || E.defaultWeight()))) : null));
    }
    // recipients of the open job that still wait for a stamp (after a partial print): pair designs with their countries here too.
    // They are planned on their own, so the free stamps count for them as well as for the new addresses above.
    const j = S.job, waiting = waitingOf(j);
    if (waiting.length) {
      const by = {}; waiting.forEach(r => { (by[r.country || ""] = by[r.country || ""] || []).push(r); });
      const stamped = r => !!(waitPlan && waitPlan.get(r.seq)), n = waiting.filter(stamped).length;
      box.append(h("div", { class: "batch" },
        h("div", { class: "bhead" }, h("b", {}, `Job #${j.id}: ${waiting.length} recipient${waiting.length > 1 ? "s" : ""} waiting for a stamp`),
          h("button", { onclick: () => E.restamp() }, "Reserve stamps for them" + (waitPlan ? ` (${n} of ${waiting.length})` : ""))),
        h("div", { class: "boxes" }, ...Object.entries(by).sort().map(([code, rs]) => countryBox(code, rs.length, rs.filter(stamped).length, "waiting",
          waitPlan ? () => whyShort(code, Math.max(...rs.map(r => r.weight_g)), "other waiting recipients") : null, "can be stamped")))));
    }
  }
  async function pair(country, batch, art, on) {
    try { S.ledger = await post("api/pair", { country, batch, art, on }); S.selDesign = null; renderStamps(); replan(); } catch (e) { say(e.message); }
  }

  // the stamp ledger: every stamp, with its status editable by hand
  function renderLedgerTable() {
    $("#ltsum").textContent = `Stamp ledger (${S.ledger.stamps.length})`;
    if (!$("#ltwrap").open) return;
    const tb = $("#ltbl tbody"); tb.replaceChildren();
    for (const s of S.ledger.stamps) {
      const sel = h("select", { onchange: async () => { try { S.ledger = await post(`api/stamp/${s.sd}/status`, { status: sel.value }); renderStamps(); replan(); } catch (e) { say(e.message); } } },
        ...["available", "used", "spoiled"].map(v => h("option", { value: v }, v)));
      sel.value = s.status;
      tb.append(h("tr", {}, h("td", {}, s.sd), h("td", {}, `B${s.batch_id}`), h("td", {}, String(s.art_id)), h("td", {}, String(s.weight)), h("td", {}, s.validity || ""), h("td", {}, sel),
        h("td", {}, s.reserved_job_id ? `#${s.reserved_job_id}` : ""), h("td", {}, (s.used_for || "").split("|")[0])));
    }
  }

  let planTimer = 0;
  async function planRows() {
    const rows = E.payload();
    if (!rows.length) { S.plan = null; S.planOf = new Map(); return; }
    try {
      const { plan } = await post("api/plan", { rows, auto: $("#auto").checked });
      const list = E.mail(); S.planOf = new Map(list.map((r, i) => [r, plan[i]]));
      S.plan = { found: plan.filter(Boolean).length, total: rows.length, missing: rows.filter((r, i) => !plan[i]).map(r => `${r.lines[0] || "?"} (${r.country || "?"}, ${r.weight} g)`) };
    } catch (e) { S.plan = null; S.planOf = new Map(); say(e.message); }
  }
  async function planWaiting() {
    const waiting = waitingOf(S.job);
    if (!waiting.length) { waitPlan = null; return; }
    try {
      const { plan } = await post("api/plan", { rows: waiting.map(r => ({ lines: r.lines, country: r.country, weight: r.weight_g })), auto: $("#auto").checked });
      waitPlan = new Map(waiting.map((r, i) => [r.seq, plan[i]]));
    } catch (e) { waitPlan = null; say(e.message); }
  }
  function replan() {
    clearTimeout(planTimer);
    planTimer = setTimeout(async () => {
      await planRows(); await planWaiting();
      E.renderRows(); renderDesigns(); renderCountries(); renderPlan();
    }, 200);
  }
  function renderPlan() {
    if (!S.mounted) return;
    const p = S.plan, box = $("#planmsg"); box.replaceChildren();
    if (p) {
      if (!p.missing.length) box.append(h("span", { class: "ok" }, `Stamps found for all ${p.total}.`));
      else box.append(h("span", { class: "err" }, `Stamps for ${p.found} of ${p.total}. Missing: ${p.missing.slice(0, 6).join(", ")}${p.missing.length > 6 ? ` and ${p.missing.length - 6} more` : ""}. `),
        h("span", { class: "hint" }, "You can print the stamped ones now: the others stay pending in the job until stamps are added. The reason is shown under each country above."));
    }
    const prof = App.profile(), pr = App.state.printers.find(x => x.id === $("#psel").value);
    $("#printinfo").textContent = E.hasPrinter() ? `Printing with profile "${prof ? prof.name : "(unsaved)"}" on ${pr ? pr.name : "the chosen printer"}. Change it in the menu.` : "No printer chosen: open the menu (top left) to pick one, or download a PDF.";
    $("#goinfo").textContent = E.hasPrinter() ? "" : "Choose a printer in the menu to print; Download PDF works without one.";
    const ready = !S.busy && p && p.found > 0, short = p && p.missing.length;
    $("#go").disabled = !ready || !E.hasPrinter(); $("#dl").disabled = !ready;
    $("#go").textContent = !p ? "Print" : short ? `Print ${p.found} of ${p.total}` : `Print ${p.total} envelope${p.total === 1 ? "" : "s"}`;
    $("#dl").textContent = short ? `Download PDF ${p.found} of ${p.total}` : "Download PDF";
  }

  function wire() {
    $("#fStamps").onchange = e => e.target.files[0] && loadStamps(e.target.files[0]).then(() => { e.target.value = ""; });
    $("#auto").onchange = () => { renderCountries(); replan(); };
    $("#jobw").onchange = () => { E.renderRows(); replan(); };
    $("#ltwrap").ontoggle = renderLedgerTable;
    $("#go").onclick = () => E.createAndRun("print"); $("#dl").onclick = () => E.createAndRun("pdf");
  }
  Object.assign(E, { refreshLedger, renderStamps, replan, renderPlan });
  E.parts.push({ tab: "prepare", html, wire });
})();
