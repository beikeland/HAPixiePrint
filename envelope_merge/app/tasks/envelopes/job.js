"use strict";
// Print tab: the jobs. Making a job from the Prepare tab (print or PDF download), the job picker, and the job's recipients with
// their actions: print or download what is left, reprint selected, approve by hand, reject, release the stamps.
(() => {
  const S = E.S;
  const html = `
  <section id="idle" hidden>
    <div class="row"><b>Nothing has been printed for this job yet.</b><span class="hint">Its stamps are held until it is printed or released.</span></div>
    <div class="row"><button id="idlePrint" class="primary">Print</button><button id="idlePdf">Download PDF</button><button id="idleRelease">Release the stamps</button></div>
  </section>
  <section>
    <h2 id="jhead"></h2>
    <div class="prog"><i id="jbar" style="width:0"></i></div>
    <div class="row">
      <button id="bPrintRest">Print remaining</button><button id="bPrintSel">Print selected</button>
      <button id="bPdfRest">PDF of remaining</button><button id="bPdfSel">PDF of selected</button>
      <button id="bRestamp" hidden title="Reserve stamps for the pending recipients that have none (upload stamps on the Prepare tab first)">Reserve stamps for the pending ones</button>
    </div>
    <div class="row">
      <button id="bSelUnscanned">Select unscanned</button><button id="bApprove">Approve selected</button>
      <button id="bReject">Reject selected</button>
      <select id="rejstamp" title="What happens to the stamp of a rejected, printed envelope"><option value="release">stamp back to pool</option><option value="spoiled">stamp spoiled</option></select>
      <button id="bCancel" title="Stop this job; stamps that are not spent go back to the pool">Cancel job, release stamps</button>
    </div>
    <table id="jtab"><thead><tr><th><input type="checkbox" id="selall" title="Select all"></th><th>#</th><th>Recipient</th><th>Stamp</th><th>Status</th></tr></thead><tbody></tbody></table>
    <div class="row"><button id="toScan" class="primary">Scan the printed envelopes &rarr;</button></div>
  </section>`;

  const jobPost = (path, body) => post(`api/jobs/${S.job.id}/${path}`, body);
  const seqs = () => [...S.sel].sort((a, b) => a - b);
  const pdfName = () => `envelopes-job-${S.job.id}.pdf`;
  const lacking = j => j.recipients.filter(r => r.status === "pending" && !r.stamp_sd).length;

  async function refreshJobs() {
    try { S.jobs = await api("api/jobs"); } catch { S.jobs = []; }
    if (!S.mounted) return;
    const sel = $("#jobsel"), cur = S.job ? String(S.job.id) : "";
    sel.replaceChildren(h("option", { value: "" }, "New job"), ...S.jobs.slice(0, 30).map(j => h("option", { value: j.id }, `#${j.id} ${E.LABEL[j.status] || j.status}, ${j.recipients} recipients`)));
    sel.value = cur; E.renderStamps();
  }
  async function loadJob(id) {
    try { S.job = await api(`api/jobs/${id}`); } catch (e) { say(e.message); S.job = null; E.renderTabs(); E.tab("prepare"); return false; }
    S.sel = new Set([...S.sel].filter(s => S.job.recipients.some(r => r.seq === s && E.OPEN(r))));
    await refreshJobs(); renderJob(); return true;
  }
  async function openJob(id, tab = "print") { if (await loadJob(id)) E.tab(tab); }
  function newJob() { S.job = null; $("#jobsel").value = ""; renderJob(); E.renderTabs(); E.renderStamps(); E.tab("prepare"); }
  async function release(id) {
    if (!confirm(`Cancel job #${id} and release its stamps?`)) return;
    try { await post(`api/jobs/${id}/cancel`); if (S.job && S.job.id === id) { S.job = null; } await E.refreshLedger(); await refreshJobs(); renderJob(); E.renderTabs(); E.tab("prepare"); say(`Job #${id} cancelled: its stamps are free again.`, "ok"); }
    catch (e) { say(e.message); }
  }

  const deliver = (id, mode, body) => mode === "pdf" ? E.savePdf(`api/jobs/${id}/pdf`, body, `envelopes-job-${id}.pdf`) : post(`api/jobs/${id}/print`, body);
  const DONE = { print: "Sent to the printer. Scan each envelope once it is out.", pdf: "PDF downloaded. Its envelopes count as printed: scan each one once it is printed." };

  /** Make a job of the Prepare tab's recipients, reserve the stamps that can be had, then print it or download its PDF. Recipients
   *  without a stamp stay in the job as pending. */
  async function createAndRun(mode) {
    const rows = E.payload(), p = S.plan, missing = p ? p.missing.length : 0, found = p ? p.found : rows.length;
    if (missing) {
      const verb = mode === "pdf" ? "Make the PDF of" : "Print";
      const yes = await App.ask({ title: "Some addresses have no stamp",
        text: `${missing} of ${rows.length} address${rows.length > 1 ? "es have" : " has"} no stamp: ${p.missing.slice(0, 5).join(", ")}${missing > 5 ? ` and ${missing - 5} more` : ""}. They stay in the job as pending and are not printed. ${verb} the other ${found} now?`,
        buttons: [{ label: `${verb} ${found}, leave ${missing} pending`, value: true, primary: true }, { label: "Cancel", value: null }] });
      if (!yes) return;
    }
    E.setBusy(true); say("");
    let job, note, cls = "ok";
    try {
      job = await post("api/jobs", { rows, profile_id: App.state.pid, weight_g: E.defaultWeight(), title: `${rows.length} envelope${rows.length === 1 ? "" : "s"}` });
      try { await post(`api/jobs/${job.id}/reserve`, { auto: $("#auto").checked, partial: missing > 0 }); }
      catch (e) { await post(`api/jobs/${job.id}/cancel`).catch(() => {}); throw e; }
    } catch (e) { say(e.message); E.setBusy(false); E.replan(); return; }
    S.rows = []; E.renderRows(); S.plan = null; S.planOf = new Map();
    try { await deliver(job.id, mode, E.printBody()); note = DONE[mode] + (missing ? ` ${missing} without a stamp stay pending.` : ""); }
    catch (e) { note = `${mode === "pdf" ? "PDF not made" : "Not printed"}: ${e.message}. Its stamps are held by job #${job.id}: try again from here, or release them.`; cls = "err"; }
    await E.refreshLedger(); await loadJob(job.id); E.tab("print"); E.setBusy(false); say(note, cls);
  }
  /** Reserve stamps for the pending recipients that have none, as far as stamps are free. */
  async function restamp() {
    E.setBusy(true); say("");
    try {
      await post(`api/jobs/${S.job.id}/reserve`, { auto: $("#auto").checked, partial: true });
      await E.refreshLedger(); await loadJob(S.job.id);
      const left = lacking(S.job);
      say(left ? `Stamps reserved. ${left} recipient${left > 1 ? "s" : ""} still without a stamp.` : "Stamps reserved for every pending recipient.", left ? "warn" : "ok");
    } catch (e) { say(e.message); }
    E.setBusy(false);
  }
  async function act(fn, ok) {
    E.setBusy(true); say("");
    try { await fn(); await E.refreshLedger(); await loadJob(S.job.id); if (ok) say(ok, "ok"); } catch (e) { say(e.message); await loadJob(S.job.id); }
    E.setBusy(false);
  }

  const chip = (cls, t) => h("span", { class: "chip " + cls }, t);
  function statusChip(r, j) {
    if (r.status === "approved") return chip("done", j.mark_on_approve ? "Done, stamp spent" : "Approved");
    if (r.status === "printed") return r.verified_at ? chip("printed", "Scanned") : chip("", "Printed: scan it");
    if (r.status === "rejected") return chip("bad", "Rejected");
    if (r.status === "skipped") return chip("", "Skipped");
    if (!r.stamp_sd) return chip("warn", "Pending: no stamp");
    return chip("", "Not printed");
  }
  function renderJob() {
    const j = S.job; if (!S.mounted) return;
    E.renderTabs();
    if (!j) return;
    const live = j.recipients.filter(r => ["printed", "approved"].includes(r.status)), seen = live.filter(r => r.verified_at).length;
    $("#jhead").textContent = `Job #${j.id}: ${E.LABEL[j.status] || j.status}` + (live.length ? `, ${seen} of ${live.length} scanned` : "") + (lacking(j) ? `, ${lacking(j)} without a stamp` : "");
    $("#jbar").style.width = live.length ? `${100 * seen / live.length}%` : "0";
    $("#idle").hidden = !(j.status === "ready" && !live.length);
    const tb = $("#jtab tbody"); tb.replaceChildren();
    j.recipients.forEach(r => {
      const cb = h("input", { type: "checkbox" }); cb.checked = S.sel.has(r.seq); cb.disabled = !E.OPEN(r);
      cb.addEventListener("change", () => { cb.checked ? S.sel.add(r.seq) : S.sel.delete(r.seq); renderButtons(); });
      tb.append(h("tr", {}, h("td", {}, cb), h("td", {}, String(r.seq + 1)), h("td", {}, r.name_lines[0] || "", h("span", { class: "hint" }, ` ${r.country || ""}`)),
        h("td", { class: "hint", title: r.stamp_sd || "" }, r.stamp_sd ? "..." + r.stamp_sd.slice(-6) : ""), h("td", {}, statusChip(r, j))));
    });
    renderButtons(); E.renderScan();
  }
  function renderButtons() {
    const j = S.job; if (!j) return;
    const recs = j.recipients, sel = recs.filter(r => S.sel.has(r.seq)), canRun = ["ready", "awaiting_approval"].includes(j.status) && !S.busy;
    const todo = recs.some(r => r.status === "pending" && r.stamp_sd);
    $("#bRestamp").hidden = !(lacking(j) && ["ready", "awaiting_approval"].includes(j.status)); $("#bRestamp").disabled = S.busy;
    $("#bPrintRest").disabled = !canRun || !E.hasPrinter() || !todo; $("#bPrintSel").disabled = !canRun || !E.hasPrinter() || !sel.length;
    $("#bPdfRest").disabled = !canRun || !todo; $("#bPdfSel").disabled = !canRun || !sel.length;
    $("#idlePrint").disabled = !canRun || !E.hasPrinter(); $("#idlePdf").disabled = !canRun;
    $("#bApprove").disabled = S.busy || j.status !== "awaiting_approval" || !sel.some(r => r.status === "printed");
    $("#bReject").disabled = S.busy || !["ready", "awaiting_approval"].includes(j.status) || !sel.length;
    $("#bSelUnscanned").disabled = !recs.some(r => r.status === "printed" && !r.verified_at);
    $("#bCancel").disabled = S.busy || E.final(j);
    $("#selall").checked = !!sel.length && sel.length === recs.filter(E.OPEN).length;
  }

  function wire() {
    $("#jobsel").onchange = e => e.target.value ? openJob(+e.target.value) : newJob();
    const run = (path, body, ok) => () => act(() => path === "pdf" ? E.savePdf(`api/jobs/${S.job.id}/pdf`, body(), pdfName()) : jobPost(path, body()), ok);
    $("#bPrintRest").onclick = run("print", () => E.printBody(), DONE.print);
    $("#bPrintSel").onclick = run("print", () => E.printBody({ seqs: seqs() }), DONE.print);
    $("#bRestamp").onclick = restamp;
    $("#bPdfRest").onclick = run("pdf", () => E.printBody(), DONE.pdf);
    $("#bPdfSel").onclick = run("pdf", () => E.printBody({ seqs: seqs() }), DONE.pdf);
    $("#idlePrint").onclick = run("print", () => E.printBody(), DONE.print); $("#idlePdf").onclick = run("pdf", () => E.printBody(), DONE.pdf);
    $("#idleRelease").onclick = () => release(S.job.id);
    $("#bApprove").onclick = () => act(() => jobPost("approve", { seqs: seqs() }), "Approved: those stamps are spent.");
    $("#bReject").onclick = () => confirm(`Reject ${S.sel.size} envelope(s)?`) && act(() => jobPost("reject", { seqs: seqs(), stamp: $("#rejstamp").value }), "Rejected.");
    $("#bCancel").onclick = () => release(S.job.id);
    $("#bSelUnscanned").onclick = () => { S.sel = new Set(S.job.recipients.filter(r => r.status === "printed" && !r.verified_at).map(r => r.seq)); renderJob(); };
    $("#selall").onchange = e => { S.sel = e.target.checked ? new Set(S.job.recipients.filter(E.OPEN).map(r => r.seq)) : new Set(); renderJob(); };
    $("#toScan").onclick = () => E.tab("scan");
  }
  Object.assign(E, { refreshJobs, loadJob, openJob, newJob, release, restamp, createAndRun, renderJob });
  E.parts.push({ tab: "print", html, wire });
})();
