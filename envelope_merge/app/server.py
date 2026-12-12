"""Envelope Merge: web UI + API (runs behind Home Assistant ingress, relative URLs only)."""
import json, os, subprocess, tempfile, threading, uuid
from pathlib import Path

import fitz
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response

from core import ipp, pwg, render
from core.addresses import COUNTRIES_FR, clean_csv_text
from core.jobs import Jobs
from core.ledger import Ledger, member_key
from core.people import People, resolve as merge_resolve
from core.store import JsonList, safe_name
from core.stampcrop import read_stamps
from core.testpattern import c6_test_pdf
import tasks
from routers import job_print as job_print_router, job_scan as job_scan_router, job_ui as job_ui_router, jobs as jobs_router

CONFIG = Path(os.environ.get("CONFIG_DIR", "/config"))
DATA = Path(os.environ.get("DATA_DIR", "/data"))
TEMPLATES = CONFIG / "templates"
PRINTERS = JsonList(CONFIG / "printers.json")
PROFILES = JsonList(CONFIG / "profiles.json")
OUT = Path(tempfile.gettempdir()) / "envelope_merge_out"
for d in (CONFIG, DATA, OUT, TEMPLATES):
    d.mkdir(parents=True, exist_ok=True)

app = FastAPI()
LEDGER = Ledger(DATA / "ledger.db")
PEOPLE = People(DATA / "people.db")
JOBS = Jobs(DATA / "jobs.db")
S = {"raw": "", "rows": [], "parser": "missing"}
app.include_router(jobs_router.make_router(JOBS, LEDGER, lambda: S["rows"]))


def _job_print_config(job, body):
    """Where and how to print a job: the request's choices, else the job's profile, else the first template."""
    prof = PROFILES.get(body.get("profile") or job.get("profile_id") or "") or {}
    return {"template": _tpath(body.get("template") or prof.get("template")),
            "uri": _printer_uri({"printer": body.get("printer") or prof.get("printer"), "uri": body.get("uri")}),
            "rotate": int(body.get("rotate", prof.get("rotate", 90))), "safe": float(body.get("safe", prof.get("safe", 0)) or 0),
            "settings": {**prof.get("settings", {}), **(body.get("settings") or {})}}


app.include_router(job_print_router.make_router(JOBS, LEDGER, PEOPLE, _job_print_config))
app.include_router(job_scan_router.make_router(JOBS, LEDGER, PEOPLE))
app.include_router(job_ui_router.make_router(PEOPLE))
tasks.load(app, {"jobs": JOBS, "ledger": LEDGER, "people": PEOPLE, "profiles": PROFILES, "printers": PRINTERS,
                 "templates": TEMPLATES, "data": DATA})



def _migrate():
    """Move the single-template / single-printer setup of earlier versions into the stores."""
    old_tpl = CONFIG / "template.svg"
    if old_tpl.exists() and not list(TEMPLATES.glob("*.svg")):
        (TEMPLATES / "Default.svg").write_bytes(old_tpl.read_bytes())
    old_p = CONFIG / "printer.json"
    printer_id = None
    if old_p.exists() and not PRINTERS.all():
        try:
            cfg = json.loads(old_p.read_text())
            if cfg.get("uri"):
                printer_id = PRINTERS.upsert({"name": "Printer", "uri": cfg["uri"]})["id"]
                old_settings = cfg.get("settings", {})
        except ValueError:
            pass
    if not PROFILES.all():
        first = sorted(TEMPLATES.glob("*.svg"))
        PROFILES.upsert({"name": "Envelope C6", "task": "envelopes", "template": first[0].stem if first else "",
                         "printer": printer_id or (PRINTERS.all()[0]["id"] if PRINTERS.all() else ""), "rotate": 90, "safe": 0,
                         "settings": {"size_mm": [114, 162], "media": "", "type": "", "source": "", "scaling": "none",
                                      "orientation": 3, "format": "auto"}})


_migrate()


def _tpath(name):
    names = sorted(p.stem for p in TEMPLATES.glob("*.svg"))
    if not name:
        if not names:
            raise HTTPException(400, "Add a template first (menu > Templates)")
        name = names[0]
    try:
        p = TEMPLATES / f"{safe_name(name)}.svg"
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not p.exists():
        raise HTTPException(400, f"Template '{name}' not found")
    return str(p)


def _printer_uri(body):
    if body.get("printer"):
        p = PRINTERS.get(body["printer"])
        if not p:
            raise HTTPException(400, "Unknown printer; add it under menu > Printers")
        return p["uri"]
    if body.get("uri"):
        return body["uri"]
    raise HTTPException(400, "Choose a printer first")


# ---- libpostal data (downloaded once into /data) ------------------------------------------
def _ensure_libpostal():
    marker = DATA / "libpostal" / ".ready"
    if marker.exists() or os.environ.get("SKIP_LIBPOSTAL_DATA"):
        S["parser"] = "ready"; return
    S["parser"] = "downloading"
    try:
        subprocess.run(["libpostal_data", "download", "all", str(DATA / "libpostal")], check=True)
        marker.touch(); S["parser"] = "ready"
    except Exception as e:                                   # noqa: BLE001
        S["parser"] = f"error: {e}"


threading.Thread(target=_ensure_libpostal, daemon=True).start()


def _need_parser():
    if S["parser"] != "ready":
        raise HTTPException(503, f"Address parser is {S['parser']} (libpostal data downloads on first start)")


def _clean(layout, omit):
    _need_parser()
    try:
        S["rows"], info = clean_csv_text(S["raw"], [c.strip().upper() for c in omit.split(",") if c.strip()], layout)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"rows": S["rows"], "names": COUNTRIES_FR, "columns": info}


# ---- pages, template, addresses ----------------------------------------------------------
@app.get("/")
def index():
    return FileResponse(Path(__file__).parent / "static" / "app.html")


@app.get("/classic")
def classic():
    """The first single-purpose page, kept until the tasks cover everything it did."""
    return FileResponse(Path(__file__).parent / "static" / "index.html")


@app.get("/api/status")
def status():
    return {"parser": S["parser"], "templates": len(list(TEMPLATES.glob("*.svg"))), "rows": len(S["rows"])}


# ---- template store -----------------------------------------------------------------------
def _tlist():
    out = []
    for p in sorted(TEMPLATES.glob("*.svg")):
        out.append({"name": p.stem, "modified": p.stat().st_mtime, **render.template_info(str(p))})
    return out


@app.get("/api/templates")
def templates():
    return _tlist()


@app.post("/api/templates")
async def add_template(file: UploadFile = File(...), name: str = Form("")):
    data = await file.read()
    tmp = OUT / "t.svg"; tmp.write_bytes(data)
    info = render.template_info(str(tmp))
    if "error" in info:
        raise HTTPException(400, info["error"])
    try:
        n = safe_name(name or file.filename)
    except ValueError as e:
        raise HTTPException(400, str(e))
    (TEMPLATES / f"{n}.svg").write_bytes(data)
    return {"name": n, "templates": _tlist()}


@app.delete("/api/templates/{name}")
def delete_template(name: str):
    p = Path(_tpath(name)); p.unlink()
    return _tlist()


@app.get("/api/templates/{name}.png")
def template_png(name: str):
    return Response(render.svg_to_png(Path(_tpath(name)).read_bytes(), 360), media_type="image/png")


# ---- printers and profiles -----------------------------------------------------------------
@app.get("/api/printers")
def printers():
    return PRINTERS.all()


@app.post("/api/printers")
def save_printer(body: dict):
    if not (body.get("name") or "").strip() or not (body.get("uri") or "").strip():
        raise HTTPException(400, "A printer needs a name and an address")
    try:
        uri = ipp.normalise_uri(body["uri"])
    except ipp.IppError as e:
        raise HTTPException(400, str(e))
    PRINTERS.upsert({"id": body.get("id"), "name": body["name"].strip(), "uri": uri})
    return PRINTERS.all()


@app.delete("/api/printers/{pid}")
def delete_printer(pid: str):
    PRINTERS.delete(pid)
    return PRINTERS.all()


@app.post("/api/printers/{pid}/query")
def query_printer(pid: str):
    p = PRINTERS.get(pid)
    if not p:
        raise HTTPException(404, "Unknown printer")
    try:
        return ipp.query(p["uri"])
    except ipp.IppError as e:
        raise HTTPException(502, str(e))


@app.get("/api/profiles")
def profiles():
    return PROFILES.all()


@app.post("/api/profiles")
def save_profile(body: dict):
    try:
        name = safe_name(body.get("name", ""))
    except ValueError as e:
        raise HTTPException(400, str(e))
    keep = {k: body.get(k) for k in ("id", "task", "template", "printer", "rotate", "safe", "settings")}
    PROFILES.upsert({**keep, "name": name, "task": keep["task"] or "envelopes"})
    return PROFILES.all()


@app.delete("/api/profiles/{pid}")
def delete_profile(pid: str):
    PROFILES.delete(pid)
    return PROFILES.all()


@app.post("/api/addresses")
async def upload_addresses(file: UploadFile = File(...), layout: str = Form("builtin"), omit: str = Form("")):
    S["raw"] = (await file.read()).decode("utf-8-sig")
    return _clean(layout, omit)


@app.post("/api/reclean")
def reclean(layout: str = Form("builtin"), omit: str = Form("")):
    if not S["raw"]:
        raise HTTPException(400, "Upload an addresses CSV first")
    return _clean(layout, omit)


# ---- people store -----------------------------------------------------------------------
def _remember(rows):
    for r in rows:
        if r.get("lines") and r.get("source") is not None:
            PEOPLE.remember(r["lines"][0], r.get("country", ""), r.get("source", ""), r.get("base"), r["lines"])


@app.post("/api/people/match")
def people_match(body: dict):
    return [PEOPLE.match((r["lines"] or [""])[0], r.get("country", ""), r.get("source", ""), r["lines"]) for r in body["rows"]]


@app.post("/api/people/confirm")
def people_confirm(body: dict):
    PEOPLE.confirm(body["name"], body["person_id"])
    return {"ok": True}


@app.get("/api/people")
def people_list():
    return [{k: p[k] for k in ("id", "name", "country", "last_mailed")} for p in PEOPLE.all()]


@app.delete("/api/people/{pid}")
def people_delete(pid: int):
    PEOPLE.delete(pid)
    return people_list()


@app.get("/api/people.csv")
def people_csv():
    return Response(PEOPLE.export_csv(), media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="people.csv"'})


# ---- stamp ledger ------------------------------------------------------------------------
def _ledger_view():
    return {"batches": LEDGER.batches(), "stamps": LEDGER.stamps(), "expiring": LEDGER.expiring()}


@app.post("/api/stamps")
async def upload_stamps(file: UploadFile = File(...)):
    p = OUT / "stamps.pdf"; p.write_bytes(await file.read())
    try:
        stamps = read_stamps(str(p))
    except Exception as e:                                   # noqa: BLE001
        raise HTTPException(400, f"Could not read stamps: {e}")
    if not stamps:
        raise HTTPException(400, "No stamps found in that PDF")
    new, seen, batch = LEDGER.add_stamps(stamps, file.filename or "")
    return {"new": new, "seen": seen, "batch": batch, **_ledger_view()}


@app.get("/api/ledger")
def ledger():
    return _ledger_view()


@app.post("/api/pair")
def pair(body: dict):
    LEDGER.pair(body["country"], int(body["batch"]), int(body["art"]), bool(body.get("on", True)))
    return _ledger_view()


@app.post("/api/batches/{bid}")
def rename_batch(bid: int, body: dict):
    LEDGER.rename_batch(bid, body.get("label", ""))
    return _ledger_view()


@app.post("/api/stamp/{sd}/status")
def stamp_status(sd: str, body: dict):
    try:
        LEDGER.set_status(sd, body["status"])
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _ledger_view()


@app.get("/api/stamp/art/{batch}/{art}.png")
def art_png(batch: int, art: int):
    png = LEDGER.png(batch_id=batch, art_id=art)
    if not png:
        raise HTTPException(404)
    return Response(png, media_type="image/png")


@app.get("/api/stamp/{sd}.png")
def stamp_png(sd: str):
    png = LEDGER.png(sd=sd)
    if not png:
        raise HTTPException(404)
    return Response(png, media_type="image/png")


def _plan(rows, auto, reuse=False):
    return LEDGER.plan(rows, auto=auto, reuse=reuse)


@app.post("/api/plan")
def plan(body: dict):
    rows = body["rows"]
    return {"plan": _plan(rows, bool(body.get("auto")))}


def _split(body, reuse=False):
    """-> (rows to print, their stamp dicts, assignments for commit, held-back rows)."""
    rows = body["rows"]
    pl = _plan(rows, bool(body.get("auto")), reuse)
    use, stamps, assign, held = [], [], [], []
    for r, p in zip(rows, pl):
        if p is None:
            held.append({"name": r["lines"][0] if r.get("lines") else "", "country": r.get("country", ""), "weight": r.get("weight") or 20}); continue
        use.append(r); stamps.append(LEDGER.get(p["sd"]))
        assign.append((p["sd"], member_key(r["lines"], r.get("country", ""))))
    return use, stamps, assign, held


@app.post("/api/preview")
def preview(body: dict):
    tpl = _tpath(body.get("template"))
    row = {"lines": body["lines"], "country": body.get("country", ""), "weight": body.get("weight")}
    p = _plan([row], bool(body.get("auto")))[0]
    sd = p["sd"] if p else None
    stamp = LEDGER.get(sd) if sd else None
    if not stamp:                                            # no matching stamp: show any stamp as a placeholder
        any_ = LEDGER.stamps()
        stamp = LEDGER.get(any_[0]["sd"]) if any_ else None
    if not stamp:
        raise HTTPException(400, "Upload a stamps PDF first")
    try:
        slots = render.template_slots(tpl)
        svg = render.build_svg(tpl, render.pad_lines(body["lines"], slots), slots, stamp)
        return Response(render.svg_to_png(svg), media_type="image/png")
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/generate")
def generate(body: dict):
    tpl = _tpath(body.get("template"))
    if not body.get("rows"):
        raise HTTPException(400, "No addresses")
    use, stamps, assign, held = _split(body)
    if not use:
        raise HTTPException(400, "No address has a stamp available: " + ", ".join(f"{h['name']} ({h['country']})" for h in held))
    try:
        pdf = render.render_pdf(tpl, [r["lines"] for r in use], stamps,
                                int(body.get("rotate", 90)), float(body.get("safe", 0) or 0))
    except ValueError as e:
        raise HTTPException(400, str(e))
    if body.get("mark_used", True):
        LEDGER.commit(assign)
        _remember(use)
    token = uuid.uuid4().hex[:12]
    (OUT / f"{token}.pdf").write_bytes(pdf)
    return {"url": f"api/download/{token}.pdf", "pages": len(use), "held": held,
            "log": [{"name": r["lines"][0], "country": r.get("country", ""), "sd": s["sd"], "art": s["art_id"], "batch": s["batch_id"], "weight": s["weight"],
                     "need": r.get("weight") or 20} for r, s in zip(use, stamps)],
            **_ledger_view()}


@app.get("/api/download/{token}.pdf")
def download(token: str):
    p = OUT / f"{token}.pdf"
    if not p.exists() or not token.isalnum():
        raise HTTPException(404)
    return FileResponse(p, media_type="application/pdf", filename="envelopes_portrait.pdf")


# ---- IPP printing -------------------------------------------------------------------------


@app.post("/api/printer/print")
def printer_print(body: dict):
    uri = _printer_uri(body)
    s = {**body.get("settings", {}), "copies": 1}
    if s.get("size_mm"):
        s["size_mm"] = tuple(float(x) for x in s["size_mm"])
    rotate, scope = int(body.get("rotate", 90)), body.get("scope")
    held, assign, use = [], [], []
    try:
        if scope == "test":
            pdf, name = c6_test_pdf(rotate), "C6 test pattern"
        else:
            tpl = _tpath(body.get("template"))
            rows = body["rows"]
            if scope == "row":
                body = {**body, "rows": [rows[int(body["index"])]]}
            use, stamps, assign, held = _split(body, reuse=(scope == "row"))
            if not use:
                raise HTTPException(400, "No stamp available for that address")
            pdf = render.render_pdf(tpl, [r["lines"] for r in use], stamps, rotate, float(body.get("safe", 0) or 0))
            name = f"Envelope {use[0]['lines'][0]}" if len(use) == 1 else f"{len(use)} envelopes"
        q = ipp.query(uri)
        fmt = s.get("format") or "auto"
        if fmt == "auto":
            fmt = ("pdf" if "application/pdf" in q["formats"] else "pwg" if "image/pwg-raster" in q["formats"]
                   else "jpeg" if "image/jpeg" in q["formats"] else None)
        if fmt is None:
            raise ipp.IppError("The printer accepts only: " + ", ".join(q["formats"]))
        dpi = int(s.get("dpi") or q["dpi"])
        if fmt == "pdf":
            parts = [(pdf, "application/pdf")]
        elif fmt == "pwg":
            parts = [(pwg.pwg_raster(pdf, dpi, s.get("type") or "", s.get("media") or "")[0], "image/pwg-raster")]
        else:
            parts = [(j, "image/jpeg") for j in pwg.jpeg_pages(pdf, dpi)]
        jobs = []
        for i, (data, mime) in enumerate(parts, 1):
            job = ipp.print_job(uri, data, name if len(parts) == 1 else f"{name} {i}/{len(parts)}", s, mime)
            if not job["ok"]:
                break
            jobs.append(job["job_id"])
    except ipp.IppError as e:
        raise HTTPException(502, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not job["ok"]:
        raise HTTPException(502, f"Printer refused the job: {job['status']} {job['message']}")
    LEDGER.commit(assign)                                    # stamps are spent only once the printer accepted the job
    _remember(use)
    return {**job, "jobs": jobs, "format": f"{fmt} @ {dpi} dpi" if fmt != "pdf" else "pdf", "held": held,
            "pages": len(fitz.open(stream=pdf, filetype="pdf")), **_ledger_view()}


@app.get("/api/printer/job/{job_id}")
def printer_job(job_id: int, printer: str = ""):
    try:
        return ipp.job_status(_printer_uri({"printer": printer}), job_id)
    except ipp.IppError as e:
        raise HTTPException(502, str(e))
