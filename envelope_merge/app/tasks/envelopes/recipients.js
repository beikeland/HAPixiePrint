"use strict";
// Prepare tab, part 1: who gets an envelope. CSV upload (cleaned and matched against remembered people, with the line-by-line
// merge of changed addresses), people picked from memory, editable lines, preview.
(() => {
  const S = E.S;
  const mkRow = r => ({ lines: r.lines, country: r.country || "", source: r.source || "", base: r.base || [...r.lines], review: Array.isArray(r.review) ? r.review : (r.review ? String(r.review).split("; ") : []), weight: "", skip: false, hist: r.hist || null, pid: r.pid || null });
  const mail = () => S.rows.filter(r => !r.skip);
  const payload = () => mail().map(r => ({ lines: r.lines.filter(l => l.trim()), country: r.country, weight: +r.weight || E.defaultWeight(), source: r.source, base: r.base }));
  E.mkRow = mkRow; E.mail = mail; E.payload = payload;

  const html = `
  <section>
    <h2>1. Recipients</h2>
    <div class="row">
      <label class="btn">Upload addresses CSV<input id="fAddr" type="file" accept=".csv,.txt" hidden></label>
      <select id="layout" title="Address layout"><option value="builtin">built-in rules</option><option value="opencage">OpenCage templates</option></select>
      <input id="omit" size="8" placeholder="No country line for" title="Country codes that get no country line, e.g. FR">
      <button id="reclean" title="Read the uploaded CSV again with the layout and country settings above" disabled>Re-clean</button>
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
  </section>`;

  async function readCsv(path, body) {
    try {
      say("");
      const d = await api(path, { method: "POST", body });
      store.set("layout", $("#layout").value); S.hasCsv = true; $("#reclean").disabled = false;
      S.names = d.names; const rows = d.rows.map(mkRow);
      S.rows = [...S.rows.filter(r => r.pid), ...rows];           // a new reading replaces the earlier CSV rows; remembered people stay
      renderRows(); await matchPeople(rows); E.replan();
    } catch (e) { say(e.message); }
  }
  const loadAddresses = file => readCsv("api/addresses", form({ file, layout: $("#layout").value, omit: $("#omit").value }));
  const reclean = () => readCsv("api/reclean", form({ layout: $("#layout").value, omit: $("#omit").value }));

  const resolveHunks = hs => hs.flatMap(x => x.kind === "mine" || (x.kind === "conflict" && x.choice === "mine") ? x.mine : x.theirs);
  async function matchPeople(rows) {
    try {
      const res = await post("api/people/match", { rows: rows.map(r => ({ lines: r.base, country: r.country, source: r.source })) });
      res.forEach((x, i) => { rows[i].hist = x; if (x.status === "same" || x.status === "changed") rows[i].lines = x.merged; });
    } catch (e) { say(e.message); }
    renderRows();
  }
  function diffBox(r, x) {
    const p = x.person, box = h("div", { class: "diff" }, h("div", { class: "ok", style: "font-size:12px" }, `changed since ${dateOf(p.last_mailed)}`));
    const line = (cls, sign, ls) => ls.map(l => h("div", { class: cls }, `${sign} ${l}`));
    x.hunks.forEach(hk => {
      if (hk.kind === "same") return;
      if (hk.kind === "theirs") box.append(...line("dl del", "-", hk.base), ...line("dl add", "+", hk.theirs));
      else if (hk.kind === "mine") box.append(...line("dl mine", "~", hk.mine));
      else {
        const pick = c => { hk.choice = c; r.lines = resolveHunks(x.hunks); renderRows(); E.replan(); };
        box.append(h("div", { class: "dl cf" }, "conflict: you edited this line and the new text changed it"),
          h("div", { class: "dl mine" }, h("button", { class: hk.choice === "mine" ? "on" : "", onclick: () => pick("mine") }, "keep yours"), ` ${hk.mine.join(" / ") || "(removed)"}`),
          h("div", { class: "dl add" }, h("button", { class: hk.choice !== "mine" ? "on" : "", onclick: () => pick("theirs") }, "use new"), ` ${hk.theirs.join(" / ") || "(removed)"}`));
      }
    });
    if (box.children.length === 1) box.append(h("div", { class: "hint" }, "no line changes"));
    return box;
  }
  function histCell(r) {
    const x = r.hist, out = h("div", { class: "chips" });
    if (r.review.length) out.append(h("div", { class: "warn", title: r.review.join("; ") }, "check: " + r.review[0] + (r.review.length > 1 ? ` (+${r.review.length - 1})` : "")));
    if (!x) return out;
    const p = x.person;
    if (x.status === "memory") out.append("from memory");
    else if (x.status === "same") out.append(h("span", { class: "ok" }, `from history (mailed ${dateOf(p.last_mailed)})` + (JSON.stringify(p.approved) !== JSON.stringify(r.base) ? ", your edits reused" : "")));
    else if (x.status === "changed") out.append(diffBox(r, x));
    else if (x.status === "possible") out.append(`Possibly ${p.name} (${x.score}%) `, h("button", { onclick: async () => { await post("api/people/confirm", { name: r.base[0], person_id: p.id }); await matchPeople([r]); E.replan(); } }, "same person"));
    else out.append("new");
    return out;
  }
  function stampCell(r) {
    if (r.skip || !S.plan) return "";
    const p = S.planOf.get(r);
    return p ? h("span", { class: "chips", title: p.sd }, `...${p.sd.slice(-6)} (${p.weight} g)`) : h("span", { class: "need" }, "needs stamp");
  }
  function renderRows() {
    if (!S.mounted) return;
    const tb = $("#rtab tbody"); tb.replaceChildren();
    S.rows.forEach((r, i) => {
      const ta = h("textarea", { rows: Math.max(3, r.lines.length) }); ta.value = r.lines.join("\n");
      ta.addEventListener("input", () => { r.lines = ta.value.split("\n"); });
      const cc = h("input", { class: "cc", maxlength: "2", value: r.country, title: S.names[r.country] || "" });
      cc.addEventListener("input", () => { r.country = cc.value.toUpperCase(); E.replan(); });
      const wt = h("input", { class: "wt", type: "number", min: "1", placeholder: String(E.defaultWeight()), value: r.weight });
      wt.addEventListener("input", () => { r.weight = wt.value; E.replan(); });
      const cb = h("input", { type: "checkbox", title: "Include in the job" }); cb.checked = !r.skip;
      cb.addEventListener("change", () => { r.skip = !cb.checked; renderRows(); E.replan(); });
      tb.append(h("tr", {}, h("td", {}, cb), h("td", { style: "cursor:pointer", title: "Preview this envelope", onclick: () => preview(r) }, String(i + 1)), h("td", {}, ta), h("td", {}, cc), h("td", {}, wt),
        h("td", {}, stampCell(r)), h("td", {}, histCell(r)),
        h("td", {}, h("button", { title: "Remove", onclick: () => { S.rows.splice(i, 1); renderRows(); E.replan(); } }, "x"))));
    });
    $("#rtab").hidden = !S.rows.length;
    const n = mail().length;
    $("#recsum").textContent = S.rows.length ? `${n} to mail` + (n < S.rows.length ? `, ${S.rows.length - n} skipped` : "") : "";
  }
  async function preview(r) {
    const box = $("#prevbox"), msg = $("#pmsg"), img = $("#pimg"); box.hidden = false; img.hidden = true; msg.className = "hint"; msg.textContent = "Rendering...";
    try {
      const res = await raw("api/preview", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ lines: r.lines.filter(l => l.trim()), country: r.country, weight: +r.weight || E.defaultWeight(), auto: $("#auto").checked, template: App.state.tpl }) });
      img.src = URL.createObjectURL(await res.blob()); img.hidden = false; msg.textContent = "Landscape template; the rotation set in the menu is applied when printing.";
    } catch (e) { msg.className = "hint err"; msg.textContent = e.message; }
  }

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
    S.memSel.clear(); S.rows.push(...add); renderMemory(); renderRows(); E.replan();
    if (add.length) say(`${add.length} added from memory.`, "ok");
  }

  function wire() {
    $("#fAddr").onchange = e => e.target.files[0] && loadAddresses(e.target.files[0]).then(() => { e.target.value = ""; });
    $("#reclean").onclick = reclean; $("#reclean").disabled = !S.hasCsv;
    $("#memBtn").onclick = openMemory; $("#memq").oninput = renderMemory; $("#memAdd").onclick = addFromMemory;
    const saved = store.get("layout"); if (saved) $("#layout").value = saved;
    renderRows();
  }
  E.renderRows = renderRows;
  E.parts.push({ tab: "prepare", html, wire });
})();
