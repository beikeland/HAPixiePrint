"use strict";
// The setup drawer: templates, printers, profiles (printer + template + print settings per task) and remembered people.
// Everything the tasks print with comes from here; App.printBody() is what a task sends along with a print request.
(() => {
  const st = App.state;
  let jobSeq = 0;
  const opt = (sel, items, pick) => { sel.replaceChildren(); for (const [v, t] of items) sel.append(h("option", { value: v }, t)); if (pick !== undefined) sel.value = pick; };
  const dirty = () => { if (st.pid) $("#pstate").textContent = "unsaved changes"; App.changed(); };

  function bindDrop(zone, input, handler) {
    input.addEventListener("change", () => input.files[0] && handler(input.files[0]).then(() => { input.value = ""; }));
    zone.addEventListener("dragover", e => { if (e.dataTransfer.types.includes("Files")) { e.preventDefault(); zone.classList.add("over"); } });
    zone.addEventListener("dragleave", () => zone.classList.remove("over"));
    zone.addEventListener("drop", e => { e.preventDefault(); zone.classList.remove("over"); if (e.dataTransfer.files[0]) handler(e.dataTransfer.files[0]); });
  }

  async function load() {
    try { [st.templates, st.printers, st.profiles] = await Promise.all(["api/templates", "api/printers", "api/profiles"].map(p => api(p))); } catch (e) { say(e.message); }
    renderTemplates(); renderPrinters(); loadPeople();
  }

  // ---- templates ----------------------------------------------------------------------------------
  function renderTemplates() {
    const box = $("#tlist"); box.replaceChildren();
    if (!st.templates.length) box.append(h("div", { class: "hint" }, "No templates yet. Add an SVG below."));
    for (const t of st.templates) {
      const meta = t.error ? h("div", { class: "need" }, t.error) : h("div", {}, `${t.width_mm} x ${t.height_mm} mm, ${t.slots} address lines`);
      box.append(h("div", { class: "titem" + (st.tpl === t.name ? " act" : "") },
        h("img", { src: `api/templates/${encodeURIComponent(t.name)}.png?m=${t.modified}`, title: "Use this template", onclick: () => { st.tpl = t.name; renderTemplates(); dirty(); } }),
        h("div", { class: "meta" }, h("b", {}, t.name), meta),
        h("button", { title: "Delete", onclick: async () => {
          if (!confirm(`Delete template "${t.name}"?`)) return;
          st.templates = await del(`api/templates/${encodeURIComponent(t.name)}`);
          if (st.tpl === t.name) st.tpl = st.templates[0] ? st.templates[0].name : "";
          renderTemplates(); dirty();
        } }, "x")));
    }
  }
  async function addTemplate(file) {
    try {
      say(""); const r = await api("api/templates", { method: "POST", body: form({ file, name: file.name.replace(/\.svg$/i, "") }) });
      st.templates = r.templates; st.tpl = r.name; $("#tTpl").textContent = `added "${r.name}"`; renderTemplates(); dirty();
    } catch (e) { say(e.message); }
  }

  // ---- printers -----------------------------------------------------------------------------------
  function fillPrinterSelect(selected) {
    const sel = $("#psel"), cur = selected !== undefined ? selected : sel.value;
    sel.replaceChildren(h("option", { value: "" }, "(choose printer)"), ...st.printers.map(p => h("option", { value: p.id }, p.name)));
    sel.value = st.printers.some(p => p.id === cur) ? cur : (st.printers[0] ? st.printers[0].id : "");
  }
  function renderPrinters() {
    const box = $("#plist"); box.replaceChildren();
    if (!st.printers.length) box.append(h("div", { class: "hint" }, "No printers yet. Add one below."));
    for (const p of st.printers) box.append(h("div", { class: "titem" }, h("div", { class: "meta" }, h("b", {}, p.name), h("div", {}, p.uri)),
      h("button", { title: "Remove", onclick: async () => { if (confirm(`Remove printer "${p.name}"?`)) { st.printers = await del(`api/printers/${p.id}`); renderPrinters(); afterPrinters(); } } }, "x")));
    fillPrinterSelect(); App.changed();
  }
  async function addPrinter() {
    try { say(""); st.printers = await post("api/printers", { name: $("#prname").value, uri: $("#praddr").value }); $("#prname").value = $("#praddr").value = ""; renderPrinters(); afterPrinters(); }
    catch (e) { say(e.message); }
  }
  function afterPrinters() {        // whichever printer is now selected gets asked what it can do
    if ($("#psel").value) printerQuery(); else { st.pq = null; $("#pinfo").textContent = "Choose or add a printer."; }
  }

  async function printerQuery() {
    const info = $("#pinfo"), id = $("#psel").value; st.pq = null;
    info.className = "hint";
    if (!id) { info.textContent = "Choose or add a printer."; return; }
    info.textContent = "Asking the printer...";
    try {
      const q = st.pq = await post(`api/printers/${id}/query`); q.id = id;
      const m = q.margins_mm, mt = Object.keys(m).length ? " | margins mm " + ["top", "bottom", "left", "right"].map(k => k[0].toUpperCase() + ":" + (m[k] || ["?"]).join("/")).join(" ") : "";
      const f = q.formats, auto = f.includes("application/pdf") ? "PDF" : f.includes("image/pwg-raster") ? `PWG raster @ ${q.dpi} dpi` : f.includes("image/jpeg") ? `JPEG @ ${q.dpi} dpi` : null;
      info.textContent = `${q.model} - ${q.state} (${q.reasons.join(", ")}) | will send: ${auto || "NOTHING (no usable format)"}${mt} | formats: ${f.join(", ")}`;
      if (!auto) info.className = "hint err";
      fillPickers(q, st.pending || {});
    } catch (e) { info.className = "hint err"; info.textContent = e.message; }
  }
  function fillPickers(q, s) {
    const c6 = q.media.find(x => /c6|114x162/i.test(x));
    const size = s.size_mm || !s.media ? (s.size_mm ? "custom" : (c6 || "custom")) : (q.media.includes(s.media) ? s.media : "custom");
    opt($("#psize"), [["custom", "Custom 114 x 162 mm"], ...q.media.map(x => [x, x])], size);
    const pick = (list, want, dflt) => list.includes(want) ? want : (want === "" ? "" : dflt);
    opt($("#ptype"), [["", "(printer default)"], ...q.types.map(x => [x, x])], pick(q.types, s.type, q.types.includes("envelope") ? "envelope" : ""));
    opt($("#psrc"), [["", "(printer default)"], ...q.sources.map(x => [x, x])], pick(q.sources, s.source, ""));
    opt($("#pscale"), [["", "(printer default)"], ...q.scaling.map(x => [x, x])], pick(q.scaling, s.scaling, q.scaling.includes("none") ? "none" : ""));
    $("#port").value = String(s.orientation != null ? s.orientation : 3); $("#pfmt").value = s.format || "auto";
  }
  function pSettings() {
    const size = $("#psize").value;
    if (!size) return st.pending || {};
    return { size_mm: size === "custom" ? [114, 162] : null, media: size === "custom" ? "" : size, type: $("#ptype").value,
      source: $("#psrc").value, scaling: $("#pscale").value, orientation: +$("#port").value, format: $("#pfmt").value };
  }

  async function printTest() {
    const j = $("#pjob");
    if (!st.pq) { j.className = "row err"; j.textContent = "Choose a printer first."; return; }
    if (!confirm(`Send the C6 test pattern (1 page) to ${st.pq.model}?`)) return;
    const my = ++jobSeq; j.className = "row"; j.textContent = "Sending...";
    try {
      const r = await post("api/printer/print", { scope: "test", rotate: +$("#rotate").value, safe: +$("#safe").value, printer: st.pq.id, settings: pSettings() });
      const warn = r.unsupported.length ? ` (printer ignored: ${r.unsupported.join(", ")})` : "";
      j.className = "row ok"; j.textContent = `Job ${r.job_id} sent (${r.format})${warn}`;
      for (let i = 0; i < 8; i++) {
        await new Promise(res => setTimeout(res, 2500)); if (my !== jobSeq) return;
        const s = await api(`api/printer/job/${r.job_id}?printer=${st.pq.id}`);
        j.textContent = `Job ${r.job_id}: ${s.state}${s.sheets != null ? `, sheets ${s.sheets}` : ""}${warn}`;
        if (["completed", "canceled", "aborted"].includes(s.state)) break;
      }
    } catch (e) { j.className = "row err"; j.textContent = e.message; }
  }

  // ---- profiles (per task) ---------------------------------------------------------------------------
  const mine = () => st.profiles.filter(p => (p.task || "envelopes") === st.task);
  function renderProfiles() {
    const list = mine(); $("#profile").replaceChildren(...list.map(p => h("option", { value: p.id }, p.name)));
    if (!list.length) { st.pid = null; $("#pstate").textContent = "no profile yet: set up below, then Save as new"; App.changed(); return; }
    applyProfile((list.find(p => p.id === st.pid) || list.find(p => p.id === store.get("profile." + st.task)) || list[0]).id);
  }
  function applyProfile(id) {
    const p = st.profiles.find(x => x.id === id); if (!p) return;
    st.pid = id; store.set("profile." + st.task, id); $("#profile").value = id;
    st.tpl = st.templates.some(t => t.name === p.template) ? p.template : (st.templates[0] ? st.templates[0].name : "");
    $("#rotate").value = String(p.rotate != null ? p.rotate : 90); $("#safe").value = p.safe || 0;
    fillPrinterSelect(p.printer || ""); st.pending = p.settings || {};
    $("#pstate").textContent = `profile "${p.name}" loaded`; renderTemplates();
    if ($("#psel").value) printerQuery(); else { st.pq = null; $("#pinfo").textContent = "Choose or add a printer."; }
    App.changed();
  }
  const profileBody = (id, name) => ({ id, name, task: st.task, template: st.tpl, printer: $("#psel").value, rotate: +$("#rotate").value, safe: +$("#safe").value, settings: pSettings() });
  async function saveProfile(body, keepId) {
    try {
      say(""); const before = new Set(st.profiles.map(p => p.id)); st.profiles = await post("api/profiles", body);
      const created = st.profiles.find(p => !before.has(p.id)); st.pid = keepId || (created ? created.id : st.pid);
      renderProfiles(); $("#pstate").textContent = "saved";
    } catch (e) { say(e.message); }
  }

  // ---- people --------------------------------------------------------------------------------------
  async function loadPeople() {
    try {
      const ps = await api("api/people"), box = $("#peoplelist"); box.replaceChildren();
      $("#pcount").textContent = `${ps.length} remembered`;
      ps.slice(0, 200).forEach(p => box.append(h("div", { class: "titem" }, h("div", { class: "meta" }, h("b", {}, p.name), h("div", {}, `${p.country || ""} - mailed ${dateOf(p.last_mailed)}`)),
        h("button", { title: "Forget", onclick: async () => { await del(`api/people/${p.id}`); loadPeople(); } }, "x"))));
    } catch { /* not essential */ }
  }

  // ---- wiring ----------------------------------------------------------------------------------------
  bindDrop($("#dTpl"), $("#fTpl"), addTemplate);
  $("#pradd").onclick = addPrinter;
  $("#pq").onclick = printerQuery;
  $("#psel").onchange = () => { st.pending = pSettings(); printerQuery(); dirty(); };
  for (const id of ["#rotate", "#safe", "#psize", "#ptype", "#psrc", "#pscale", "#port", "#pfmt"]) $(id).onchange = dirty;
  $("#profile").onchange = e => applyProfile(e.target.value);
  $("#psave").onclick = () => { const p = App.profile(); if (!p) return say("Pick or create a profile first (Save as new)"); saveProfile(profileBody(p.id, p.name), p.id); };
  $("#psaveas").onclick = async () => { const n = $("#pnewname").value.trim(); if (!n) return say("Type a name for the new profile"); await saveProfile(profileBody(undefined, n), null); $("#pnewname").value = ""; };
  $("#pdel").onclick = async () => {
    const p = App.profile();
    if (p && confirm(`Delete profile "${p.name}"?`)) { st.profiles = await del(`api/profiles/${p.id}`); st.pid = null; renderProfiles(); }
  };
  $("#ptest").onclick = printTest;

  App.setup = { load, renderProfiles };
  App.printBody = extra => ({ profile: st.pid, printer: $("#psel").value, template: st.tpl, rotate: +$("#rotate").value, safe: +$("#safe").value, settings: pSettings(), ...extra });
})();
