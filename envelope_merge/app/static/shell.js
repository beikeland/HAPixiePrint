"use strict";
// The shell every task runs in: helpers shared by all scripts, the task registry and the drawer. A task's ui.js calls
// App.registerTask({id, mount(root), unmount()}); the shell mounts it into #task. Tasks keep their own state inside their
// own closure and read the shared setup (App.state: profile, printer, template; App.printBody()) rather than asking again.
const $ = s => document.querySelector(s);
const h = (tag, attrs = {}, ...kids) => { const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) k.startsWith("on") ? e.addEventListener(k.slice(2), v) : k === "class" ? e.className = v : e.setAttribute(k, v);
  for (const c of kids) e.append(c); return e; };
const store = { get(k) { try { return localStorage.getItem(k); } catch { return null; } }, set(k, v) { try { localStorage.setItem(k, v); } catch { /* storage may be unavailable */ } } };

const errText = d => !d ? "" : typeof d === "string" ? d : d.message
  ? d.message + (d.shortfall ? ": " + d.shortfall.map(x => `${x.name} (${x.country || "?"}, ${x.weight_g} g)`).join(", ") : "") : JSON.stringify(d);
async function raw(path, opts) {
  const r = await fetch(path, opts);
  if (!r.ok) { let m = r.statusText; try { m = errText((await r.json()).detail) || m; } catch { /* not json */ } throw new Error(m); }
  return r;
}
const api = (path, opts) => raw(path, opts).then(r => r.json());
const post = (path, body) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
const del = path => api(path, { method: "DELETE" });
const form = o => { const f = new FormData(); for (const [k, v] of Object.entries(o)) f.append(k, v); return f; };
const say = (t, cls = "err") => { const m = $("#msg"); m.className = t ? cls : ""; m.textContent = t || ""; };
const dateOf = ts => ts ? new Date(ts * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "";
const loadScript = src => new Promise((ok, no) => { const s = document.createElement("script"); s.src = src; s.onload = ok; s.onerror = () => no(new Error("Could not load " + src)); document.head.append(s); });

const App = {
  state: { tasks: [], task: null, profiles: [], printers: [], templates: [], pid: null, tpl: "", pending: {}, pq: null },
  tasks: {},
  registerTask(def) { App.tasks[def.id] = def; },
  profile() { return App.state.profiles.find(p => p.id === App.state.pid) || null; },
  changed() { document.dispatchEvent(new Event("app:setup")); },       // profile, printer, template or print settings changed
  setQuery(params) { try { history.replaceState(null, "", "?" + new URLSearchParams({ task: App.state.task, ...params })); } catch { /* ignore */ } },

  /** A small modal question: App.ask({title, text, buttons: [{label, value, primary}]}) -> the chosen value (null for Esc). */
  ask({ title, text, buttons }) {
    return new Promise(res => {
      const dlg = h("dialog"), done = v => { dlg.close(); dlg.remove(); res(v); };
      Object.assign(dlg.style, { maxWidth: "480px", border: "1px solid var(--line)", borderRadius: "10px", background: "var(--card)", color: "var(--fg)", padding: "16px" });
      dlg.append(h("h2", {}, title), h("p", {}, text), h("div", { class: "row" }, ...buttons.map(b => h("button", { class: b.primary ? "primary" : "", onclick: () => done(b.value) }, b.label))));
      dlg.addEventListener("cancel", e => { e.preventDefault(); done(null); });
      document.body.append(dlg); dlg.showModal();
    });
  },

  drawer(open) {
    $("#drawer").classList.toggle("open", open);
    $("#scrim").classList.toggle("on", open && !document.body.classList.contains("pinned"));
  },

  showTask(id) {
    const def = App.tasks[id]; if (!def) return;
    App.tasks[App.state.task]?.unmount?.();
    App.state.task = id; store.set("task", id); $("#taskSel").value = id;
    if (new URLSearchParams(location.search).get("task") !== id) App.setQuery({});
    App.setup.renderProfiles();                       // this task's profiles; the first one is applied
    $("#task").replaceChildren(); say("");
    def.mount($("#task"));
  },

  async boot() {
    $("#menu").onclick = () => App.drawer(!$("#drawer").classList.contains("open") && !document.body.classList.contains("pinned"));
    $("#scrim").onclick = () => App.drawer(false);
    $("#pin").onclick = () => { const p = document.body.classList.toggle("pinned"); store.set("pin", p ? "1" : "0"); $("#pin").textContent = p ? "Unpin" : "Pin"; App.drawer(p); };
    if (store.get("pin") === "1") { document.body.classList.add("pinned"); $("#pin").textContent = "Unpin"; }
    api("api/status").then(s => { if (s.parser !== "ready") $("#status").textContent = "Address parser: " + s.parser; }).catch(() => {});
    try {
      App.state.tasks = await api("api/tasks");
      for (const t of App.state.tasks) { if (t.css) document.head.append(h("link", { rel: "stylesheet", href: t.css })); for (const src of t.scripts) await loadScript(src); }
    } catch (e) { say(e.message); return; }
    $("#taskSel").replaceChildren(...App.state.tasks.map(t => h("option", { value: t.id }, t.name)));
    $("#taskSel").onchange = e => App.showTask(e.target.value);
    await App.setup.load();
    const want = new URLSearchParams(location.search).get("task") || store.get("task");
    App.showTask(App.state.tasks.some(t => t.id === want) ? want : App.state.tasks[0]?.id);
    if (!App.state.printers.length && !document.body.classList.contains("pinned")) App.drawer(true);      // nothing to print on yet
  },
};
