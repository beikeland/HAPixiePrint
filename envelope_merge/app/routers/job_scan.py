"""/api/jobs/{id}/verify and /verification: check a scanned Data Matrix against the stamp reserved for a recipient (named
recipient, or looked up across the job) and record which envelopes have been verified. Also serves the zxing-wasm files the
scanner needs (/vendor, put there by the Dockerfile); /scan now leads to the jobs page."""
import base64
import binascii
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse

from core.approval import approve_recipients
from core.jobs import VERIFIABLE, JobError, Jobs
from core.ledger import Ledger
from core.people import People


def make_router(jobs: Jobs, ledger: Ledger, people: People) -> APIRouter:
    router = APIRouter()
    static = Path(__file__).resolve().parent.parent / "static"

    def payload_of(body):
        """-> (bytes, text or None) of the scanned symbol. payload_b64 is the exact byte content (zxing's `bytes`); text alone is
        accepted too and compared as UTF-8."""
        text = body.get("text")
        if body.get("payload_b64"):
            try:
                return base64.b64decode(body["payload_b64"], validate=True), text
            except (binascii.Error, ValueError, TypeError):
                raise HTTPException(400, "payload_b64 is not valid base64")
        if isinstance(text, str) and text:
            return text.encode("utf-8"), text
        raise HTTPException(400, "Send the scanned payload as payload_b64 (bytes) or text")

    def stored_matrix(r):
        st = ledger.get(r["stamp_sd"]) if r["stamp_sd"] else None
        return st["dm"] if st else None

    def same(dm, raw, text):
        return bool(dm) and (dm["bytes"] == raw or (text is not None and dm.get("text") == text))

    def name_of(r):
        return r["name_lines"][0] if r["name_lines"] else ""

    @router.post("/api/jobs/{job_id}/verify")
    def verify(job_id: int, body: dict):
        """body: {payload_b64 | text, seq?, approve?}. With seq the scan must be the stamp reserved for that recipient; without, the
        recipient is found from the payload. -> {result: match | mismatch | unknown, seq?, name?, reason?, first_scan?, verification}.
        match: the stamp is the recipient's and the envelope exists (printed or approved), and it is recorded as verified.
        mismatch: a known stamp, but not that recipient's (wrong envelope, a stamp from elsewhere, or a recipient that has no
        printed envelope). unknown: the payload is not a stamp of this job (looked up across the job) or of the ledger at all
        (named recipient). Only stamps whose Data Matrix was stored at upload can be checked.
        With approve: true a match also approves a printed recipient (its stamp is spent); `approved` says whether the stamp is
        now spent, `approve_error` why it could not be."""
        raw, text = payload_of(body)
        try:
            job = jobs.get(job_id)
        except KeyError:
            raise HTTPException(404, "No such job")
        recs = {r["seq"]: r for r in job["recipients"]}
        seq = body.get("seq")
        target = None
        if seq is not None:
            try:
                target = recs[int(seq)]
            except (KeyError, ValueError, TypeError):
                raise HTTPException(404, "No such recipient")
            if not stored_matrix(target):
                raise HTTPException(409, "No Data Matrix is stored for the stamp of this recipient, so it cannot be checked")

        hits = [r for r in recs.values() if same(stored_matrix(r), raw, text)]
        hits.sort(key=lambda r: (r["status"] not in VERIFIABLE, r["seq"]))      # a live envelope outranks a rejected one
        hit = hits[0] if hits else None

        def out(result, r=None, **extra):
            d = {"result": result, **extra}
            if r:
                d.update(seq=r["seq"], name=name_of(r))
            d["verification"] = jobs.verification(job_id)
            d["job_status"] = jobs.get(job_id)["status"]
            return d

        if target is not None:
            if hit is not None and hit["seq"] == target["seq"]:
                pass
            elif hit is not None:
                return out("mismatch", target, reason="This stamp is reserved for another recipient",
                           found={"seq": hit["seq"], "name": name_of(hit)})
            elif ledger.find_by_payload(raw):
                return out("mismatch", target, reason="This stamp is not one of this job's")
            else:
                return out("unknown", target)
            hit = target
        elif hit is None:
            return out("unknown", known_stamp=bool(ledger.find_by_payload(raw)))

        if hit["status"] not in VERIFIABLE:
            return out("mismatch", hit, reason=f"This recipient is {hit['status']}: no printed envelope should carry this stamp")
        first = jobs.mark_verified(job_id, hit["seq"])
        extra = {"approved": hit["status"] == "approved"}
        if body.get("approve") and hit["status"] == "printed":
            try:
                approve_recipients(jobs, ledger, people, job_id, jobs.to_approve(job_id, seqs=[hit["seq"]]))
                extra["approved"] = True
            except JobError as e:
                extra["approve_error"] = str(e)
        return out("match", hit, first_scan=first, **extra)

    @router.get("/api/jobs/{job_id}/verification")
    def verification(job_id: int):
        try:
            return jobs.verification(job_id)
        except KeyError:
            raise HTTPException(404, "No such job")

    @router.get("/scan")
    def scan_page(request: Request):
        return RedirectResponse("jobs" + ("?" + request.url.query if request.url.query else ""))

    @router.get("/vendor/{name}")
    def vendor(name: str):
        types = {"zxing-reader.js": "text/javascript", "zxing_reader.wasm": "application/wasm"}
        if name not in types or not (static / "vendor" / name).is_file():
            raise HTTPException(404, "Decoder file missing (it is added when the add-on image is built)")
        return FileResponse(static / "vendor" / name, media_type=types[name])

    return router
