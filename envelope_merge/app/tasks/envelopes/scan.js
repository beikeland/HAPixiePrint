"use strict";
// Scan tab: confirm each printed envelope by scanning its Data Matrix. A match spends the stamp (unless switched off).
(() => {
  const S = E.S;
  const html = `
  <section>
    <div class="row"><b id="shead"></b></div>
    <div class="prog"><i id="sbar" style="width:0"></i></div>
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
  <section>
    <h2>Still to scan</h2><div id="unscanned" class="hint"></div>
    <div class="row"><button id="backPrint">&larr; Back to print</button><button id="newJob2">New job</button></div>
  </section>`;

  function scanUi(on) { if (!S.mounted) return; $("#start").hidden = on; $("#stop").hidden = !on; }
  function renderScan() {
    const j = S.job; if (!j || !S.mounted) return;
    const live = j.recipients.filter(r => ["printed", "approved"].includes(r.status)), todo = live.filter(r => !r.verified_at);
    $("#shead").textContent = live.length ? `${live.length - todo.length} of ${live.length} scanned` : "Nothing printed yet: print the job first.";
    $("#sbar").style.width = live.length ? `${100 * (live.length - todo.length) / live.length}%` : "0";
    $("#unscanned").textContent = !live.length ? "" : todo.length ? todo.map(r => `${r.seq + 1}. ${r.name_lines[0] || ""}`).join(", ") : (E.final(j) ? "Job complete." : "Everything is scanned.");
    const who = $("#who"), keep = who.value; who.length = 1;
    live.forEach(r => who.add(new Option(`${r.seq + 1}. ${r.name_lines[0] || ""}`, r.seq))); who.value = keep;
  }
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
      await E.refreshLedger(); await E.loadJob(j.id);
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
  function wire() {
    $("#start").onclick = startCamera; $("#stop").onclick = () => { Scanner.stop($("#v")); scanUi(false); };
    $("#who").onchange = () => Scanner.forget();
    $("#file").onchange = e => scanPhoto(e.target.files[0]);
    $("#backPrint").onclick = () => E.tab("print"); $("#newJob2").onclick = () => E.newJob();
  }
  Object.assign(E, { scanUi, renderScan, onScan });
  E.parts.push({ tab: "scan", html, wire });
})();
