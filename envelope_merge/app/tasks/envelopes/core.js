"use strict";
// Envelopes task, shared part: state, small helpers and the tab bar. The other files add their sections to E.parts and their
// functions to E; ui.js assembles the tabs from the parts and mounts them.
const E = {
  S: { rows: [], names: {}, hasCsv: false, ledger: { batches: [], stamps: [], expiring: [] }, plan: null, planOf: new Map(), jobs: [], job: null, sel: new Set(),
       people: null, memSel: new Set(), busy: false, selDesign: null, mounted: false, tab: "prepare" },
  parts: [],                                  // {tab: "prepare" | "print" | "scan", html, wire()}
  LABEL: { draft: "draft", ready: "ready to print", printing: "printing", awaiting_approval: "printed, waiting for scans", completed: "complete", cancelled: "cancelled", failed: "failed" },
  OPEN: r => !["approved", "rejected", "skipped"].includes(r.status),
  final: j => ["completed", "cancelled", "failed"].includes(j.status),
  defaultWeight: () => +$("#jobw").value || 20,
  hasPrinter: () => !!$("#psel").value,
  printBody: extra => App.printBody(extra),
  setBusy(on) { E.S.busy = on; E.renderPlan(); E.renderJob(); },

  /** Show one of the tabs. Print and Scan need a job; without one the Prepare tab stays. */
  tab(name) {
    const S = E.S; if (name !== "prepare" && !S.job) name = "prepare";
    S.tab = name;
    for (const p of ["prepare", "print", "scan"]) { $(`#tab-${p}`).hidden = p !== name; $(`#tabs [data-tab=${p}]`).classList.toggle("on", p === name); }
    if (name !== "scan") { Scanner.stop($("#v")); E.scanUi(false); }
    App.setQuery({ tab: name, ...(S.job ? { job: S.job.id } : {}) });
  },
  renderTabs() {
    const j = E.S.job, live = j ? j.recipients.filter(r => ["printed", "approved"].includes(r.status)) : [], seen = live.filter(r => r.verified_at).length;
    $("#tabs [data-tab=print]").disabled = !j; $("#tabs [data-tab=scan]").disabled = !j;
    $("#tabs [data-tab=print]").textContent = j ? `2 Print (job #${j.id})` : "2 Print";
    $("#tabs [data-tab=scan]").textContent = live.length ? `3 Scan (${seen} of ${live.length})` : "3 Scan";
  },

  /** POST for a PDF and hand it to the browser as a download. */
  async savePdf(path, body, filename) {
    const blob = await (await raw(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })).blob();
    const url = URL.createObjectURL(blob), a = h("a", { href: url, download: filename });
    document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 15000);
  },
};
