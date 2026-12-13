"""Render a set of recipients with their stamps and send them to an IPP printer in one print job."""
from . import ipp, pwg, render


def send_pdf(uri, pdf, name, settings):
    """Send the PDF in the best format the printer accepts (pdf, else PWG raster, else JPEG pages).
    -> {ok, jobs, format, status, message}. Raises ipp.IppError if the printer is unreachable or takes no usable format."""
    s = {**settings, "copies": 1}
    if s.get("size_mm"):
        s["size_mm"] = tuple(float(x) for x in s["size_mm"])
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
    ids, job = [], None
    for i, (data, mime) in enumerate(parts, 1):
        job = ipp.print_job(uri, data, name if len(parts) == 1 else f"{name} {i}/{len(parts)}", s, mime)
        if not job["ok"]:
            break
        ids.append(job["job_id"])
    return {"ok": bool(job and job["ok"]), "jobs": ids, "format": f"{fmt} @ {dpi} dpi" if fmt != "pdf" else "pdf",
            "status": job and job.get("status"), "message": job and job.get("message"),
            "job_id": (job or {}).get("job_id"), "unsupported": (job or {}).get("unsupported", [])}


def job_pdf(cfg, rows_lines, stamps):
    """cfg: {template, rotate, safe, ...}; rows_lines/stamps: one entry per envelope, in print order. -> PDF bytes."""
    return render.render_pdf(cfg["template"], rows_lines, stamps, cfg["rotate"], cfg["safe"])


def print_recipients(cfg, rows_lines, stamps, name):
    """As job_pdf, then send it to cfg['uri'] (with cfg['settings'])."""
    pdf = job_pdf(cfg, rows_lines, stamps)
    return {**send_pdf(cfg["uri"], pdf, name, cfg["settings"]), "pages": len(rows_lines)}
