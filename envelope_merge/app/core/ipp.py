"""IPP printing through `ipptool` (CUPS): query a printer's capabilities, submit PDF jobs, read job status."""
import os, plistlib, re, subprocess, tempfile

TIMEOUT = 20
QUERY_ATTRS = ("printer-make-and-model,printer-state,printer-state-reasons,printer-info,document-format-supported,"
               "media-supported,media-ready,media-source-supported,media-type-supported,print-scaling-supported,"
               "orientation-requested-supported,sides-supported,media-bottom-margin-supported,"
               "media-top-margin-supported,media-left-margin-supported,media-right-margin-supported,"
               "ipp-versions-supported,operations-supported,printer-resolution-supported,"
               "pwg-raster-document-resolution-supported,pwg-raster-document-type-supported,urf-supported")


JOB_ATTRS = {"copies", "sides", "print-scaling", "orientation-requested", "media", "media-col"}


class IppError(Exception):
    pass


def normalise_uri(text):
    t = (text or "").strip()
    if not t:
        raise IppError("Enter the printer address, e.g. epson5de1d1.lan or ipp://host/ipp/print")
    if "://" not in t:
        t = "ipp://" + t
    if re.fullmatch(r"ipps?://[^/]+", t):
        t += "/ipp/print"
    return t


def _run(uri, test_text, variables=None):
    with tempfile.TemporaryDirectory() as d:
        tf = os.path.join(d, "t.test")
        open(tf, "w").write(test_text)
        cmd = ["ipptool", "-X", "-T", str(TIMEOUT)]
        for k, v in (variables or {}).items():
            cmd += ["-d", f"{k}={v}"]
        try:
            p = subprocess.run(cmd + [uri, tf], capture_output=True, timeout=TIMEOUT + 15)
        except FileNotFoundError:
            raise IppError("ipptool is not installed (apt package cups-ipp-utils)")
        except subprocess.TimeoutExpired:
            raise IppError("Printer did not answer in time")
    try:
        t = plistlib.loads(p.stdout)["Tests"][0]
    except Exception:                                        # noqa: BLE001
        raise IppError((p.stderr or p.stdout).decode(errors="replace").strip() or "No answer from printer")
    groups = t.get("ResponseAttributes", [])
    return t.get("StatusCode", ""), groups


def _flat(groups):
    out = {}
    for g in groups:
        out.update(g)
    return out


def _as_list(v):
    return v if isinstance(v, list) else [v]


def _mm(v):
    return round(v / 100, 2)


def query(uri):
    uri = normalise_uri(uri)
    status, groups = _run(uri, f"""{{
  NAME "Get-Printer-Attributes"
  OPERATION Get-Printer-Attributes
  GROUP operation-attributes-tag
  ATTR charset attributes-charset utf-8
  ATTR language attributes-natural-language en
  ATTR uri printer-uri $uri
  ATTR keyword requested-attributes {QUERY_ATTRS}
}}""")
    a = _flat(groups)
    if not status.startswith("successful"):
        raise IppError(f"Printer answered: {status} {a.get('status-message', '')}")
    margins = {k: [_mm(x) for x in _as_list(a[f"media-{k}-margin-supported"])]
               for k in ("top", "bottom", "left", "right") if f"media-{k}-margin-supported" in a}
    return {"uri": uri, "model": a.get("printer-make-and-model") or a.get("printer-info"),
            "state": {3: "idle", 4: "processing", 5: "stopped"}.get(a.get("printer-state"), a.get("printer-state")),
            "reasons": _as_list(a.get("printer-state-reasons", "none")),
            "formats": _as_list(a.get("document-format-supported", [])),
            "media": _as_list(a.get("media-supported", [])), "media_ready": _as_list(a.get("media-ready", [])),
            "sources": _as_list(a.get("media-source-supported", [])), "types": _as_list(a.get("media-type-supported", [])),
            "scaling": _as_list(a.get("print-scaling-supported", [])),
            "orientations": _as_list(a.get("orientation-requested-supported", [])),
            "resolutions": [str(x) for x in _as_list(a.get("printer-resolution-supported", []))],
            "dpi": _pick_dpi(a), "urf": [str(x) for x in _as_list(a.get("urf-supported", []))],
            "margins_mm": margins, "raw_keys": sorted(a)}


def _pick_dpi(a):
    """Raster resolution to use: 300 if offered, else the lowest offered above 300, else the highest."""
    vals = []
    for key in ("pwg-raster-document-resolution-supported", "printer-resolution-supported"):
        for x in _as_list(a.get(key, [])):
            m = re.findall(r"\d+", str(x))
            if m:
                vals.append(int(m[0]))
        if vals:
            break
    if not vals or 300 in vals:
        return 300
    above = sorted(v for v in vals if v >= 300)
    return above[0] if above else max(vals)


def media_size_mm(keyword):
    m = re.search(r"_(\d+(?:\.\d+)?)x(\d+(?:\.\d+)?)(mm|in)$", keyword or "")
    if not m:
        return None
    f = 25.4 if m[3] == "in" else 1
    return float(m[1]) * f, float(m[2]) * f


def print_job(uri, data, name, s, mime="application/pdf"):
    """s: size_mm (w, h) or media keyword, type, source, scaling, orientation (3-6 or 0 = leave to printer), copies."""
    uri = normalise_uri(uri)
    w, h = s.get("size_mm") or media_size_mm(s.get("media")) or (114.0, 162.0)
    members = [f"MEMBER collection media-size {{MEMBER integer x-dimension {round(w * 100)} "
               f"MEMBER integer y-dimension {round(h * 100)}}}"]
    if s.get("type"):
        members.append(f"MEMBER keyword media-type {s['type']}")
    if s.get("source"):
        members.append(f"MEMBER keyword media-source {s['source']}")
    attrs = [f"ATTR integer copies {int(s.get('copies', 1))}", "ATTR keyword sides one-sided"]
    if s.get("scaling"):
        attrs.append(f"ATTR keyword print-scaling {s['scaling']}")
    if int(s.get("orientation") or 0):
        attrs.append(f"ATTR enum orientation-requested {int(s['orientation'])}")
    if s.get("media") and not s.get("size_mm"):
        attrs.append(f"ATTR keyword media {s['media']}")
        members = [m for m in members if "media-size" not in m]
    if members:
        attrs.append("ATTR collection media-col {" + " ".join(members) + "}")
    safe_name = re.sub(r'[^A-Za-z0-9 ._-]', "", name)[:60] or "Envelopes"
    with tempfile.NamedTemporaryFile(suffix=".bin", delete=False) as f:
        f.write(data); path = f.name
    try:
        status, groups = _run(uri, f"""{{
  NAME "Print-Job"
  OPERATION Print-Job
  GROUP operation-attributes-tag
  ATTR charset attributes-charset utf-8
  ATTR language attributes-natural-language en
  ATTR uri printer-uri $uri
  ATTR name requesting-user-name "envelope-merge"
  ATTR name job-name "{safe_name}"
  ATTR mimeMediaType document-format {mime}
  GROUP job-attributes-tag
  {chr(10).join('  ' + x for x in attrs).strip()}
  FILE $filename
}}""", {"filename": path})
    finally:
        os.unlink(path)
    a = _flat(groups)
    ok = status.startswith("successful")
    return {"ok": ok, "status": status, "message": a.get("status-message", ""), "job_id": a.get("job-id"),
            "state": a.get("job-state"),
            "unsupported": sorted({k for g in groups[1:] for k in g if k in JOB_ATTRS}) if ok else []}


def job_status(uri, job_id):
    uri = normalise_uri(uri)
    status, groups = _run(uri, f"""{{
  NAME "Get-Job-Attributes"
  OPERATION Get-Job-Attributes
  GROUP operation-attributes-tag
  ATTR charset attributes-charset utf-8
  ATTR language attributes-natural-language en
  ATTR uri printer-uri $uri
  ATTR integer job-id {int(job_id)}
  ATTR keyword requested-attributes job-state,job-state-reasons,job-impressions-completed,job-media-sheets-completed
}}""")
    a = _flat(groups)
    states = {3: "pending", 4: "pending-held", 5: "processing", 6: "processing-stopped", 7: "canceled", 8: "aborted", 9: "completed"}
    return {"status": status, "state": states.get(a.get("job-state"), a.get("job-state")),
            "reasons": _as_list(a.get("job-state-reasons", "none")), "sheets": a.get("job-media-sheets-completed")}
