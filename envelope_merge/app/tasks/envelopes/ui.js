"use strict";
// Envelopes task entry: the tab bar (Prepare, Print, Scan) around the parts the other files registered, and mounting.
(() => {
  const S = E.S;
  const SKELETON = `
<div class="row"><select id="jobsel" aria-label="Job"></select><span class="hint" id="printinfo"></span></div>
<div class="tabs" id="tabs"><button data-tab="prepare">1 Prepare</button><button data-tab="print">2 Print</button><button data-tab="scan">3 Scan</button></div>
${["prepare", "print", "scan"].map(t => `<div class="tabpane" id="tab-${t}" hidden>${E.parts.filter(p => p.tab === t).map(p => p.html).join("")}</div>`).join("")}`;

  async function mount(root) {
    root.innerHTML = SKELETON; S.mounted = true;
    $("#tabs").onclick = e => { const b = e.target.closest("[data-tab]"); if (b && !b.disabled) E.tab(b.dataset.tab); };
    E.parts.forEach(p => p.wire());
    E.renderTabs(); E.renderPlan();
    const q = new URLSearchParams(location.search), id = S.job ? S.job.id : q.get("job");
    E.tab("prepare");
    await Promise.all([E.refreshLedger(), E.refreshJobs()]);
    if (id && await E.loadJob(+id)) E.tab(q.get("tab") === "scan" ? "scan" : q.get("tab") === "prepare" ? "prepare" : "print");
  }
  function unmount() { Scanner.stop($("#v")); S.mounted = false; }

  document.addEventListener("app:setup", () => { if (S.mounted) { E.renderPlan(); E.renderJob(); } });
  App.registerTask({ id: "envelopes", mount, unmount, debug: { S, E } });
})();
