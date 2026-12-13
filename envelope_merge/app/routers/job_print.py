"""/api/jobs/{id}/print, /pdf, /approve and /reject: print a job's envelopes (all, a selection or a range, again if one came out
wrong) or get them as a PDF, then let the operator confirm which ones are good (only then are their stamps spent) or reject the ones dropped."""
from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

from core import ipp, printing
from core.approval import approve_recipients
from core.jobs import JobError, Jobs
from core.ledger import Ledger, StampError
from core.people import People


def make_router(jobs: Jobs, ledger: Ledger, people: People, print_config) -> APIRouter:
    """print_config(job, body, need_printer=True) -> {template, uri, rotate, safe, settings}, raising HTTPException if something is
    missing (the printer only when need_printer)."""
    router = APIRouter(prefix="/api/jobs")

    def guarded(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except KeyError:
            raise HTTPException(404, "No such job or recipient")
        except (JobError, StampError) as e:
            raise HTTPException(400, str(e))

    def run(job_id, body, deliver, need_printer):
        """Pick the recipients, check their stamps are still held, hand them to deliver(cfg, lines, stamps, name) and record the
        outcome: what was delivered becomes printed, with its stamps still held until approval. deliver raises HTTPException
        when it fails, and then nothing is recorded as printed."""
        body = body or {}
        job = guarded(jobs.get, job_id)
        cfg = print_config(job, body, need_printer)
        plan = guarded(jobs.begin_print, job_id, body.get("seqs"), body.get("range"))
        ok = False
        try:
            held = ledger.reserved_for(job_id)
            lost = [s for s, sd in plan["stamps"].items() if sd not in held]
            if lost:
                raise HTTPException(409, {"message": "A reserved stamp is no longer available", "recipients": lost})
            recs = {r["seq"]: r for r in job["recipients"]}
            seqs = plan["seqs"]
            name = f"Envelope {recs[seqs[0]]['name_lines'][0]}" if len(seqs) == 1 and recs[seqs[0]]["name_lines"] else f"{len(seqs)} envelopes (job {job_id})"
            result = deliver(cfg, [recs[s]["lines"] for s in seqs], [ledger.get(plan["stamps"][s]) for s in seqs], name)
            ok = True
        finally:
            after = jobs.end_print(job_id, plan["seqs"] if ok else [])
        return after, plan["seqs"], result

    @router.post("/{job_id}/print")
    def print_job(job_id: int, body: dict = None):
        """body: {seqs?: [recipient numbers], range?: [first, last], plus optional profile/template/printer/rotate/safe/settings}.
        Without seqs or range, prints every recipient not printed yet. Recipients already printed can be selected again to
        reprint them with the same stamp. Stamps stay reserved until approval."""
        def send(cfg, lines, stamps, name):
            try:
                result = printing.print_recipients(cfg, lines, stamps, name)
            except ipp.IppError as e:
                raise HTTPException(502, str(e))
            except ValueError as e:
                raise HTTPException(400, str(e))
            if not result["ok"]:
                raise HTTPException(502, f"Printer refused the job: {result.get('status')} {result.get('message')}")
            return result
        after, printed, result = run(job_id, body, send, True)
        return {"job": after, "printed": printed, "printer": result}

    @router.post("/{job_id}/pdf")
    def pdf_job(job_id: int, body: dict = None):
        """Same selection and the same effects as /print (the recipients count as printed and keep their stamps until approved),
        but the envelopes come back as a PDF to print elsewhere instead of going to a printer. No printer needed."""
        def make(cfg, lines, stamps, name):
            try:
                return printing.job_pdf(cfg, lines, stamps)
            except ValueError as e:
                raise HTTPException(400, str(e))
        _, _, pdf = run(job_id, body, make, False)
        return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="envelopes-job-{job_id}.pdf"'})

    @router.post("/{job_id}/approve")
    def approve(job_id: int, body: dict = None):
        """body: {seqs?: [...], range?: [first, last], all?: true}: say which printed recipients came out right. Their stamps are
        marked used (or just released if the job has mark_on_approve off) and their people records updated."""
        body = body or {}
        if not (body.get("all") or body.get("seqs") or body.get("range")):
            raise HTTPException(400, "Say which recipients to approve: seqs, range, or all: true")
        recs = guarded(jobs.to_approve, job_id, body.get("seqs"), body.get("range"), bool(body.get("all")))
        return guarded(approve_recipients, jobs, ledger, people, job_id, recs)

    @router.post("/{job_id}/reject")
    def reject(job_id: int, body: dict = None):
        """body: {seqs?: [...], range?: [first, last], stamp?: "release" | "spoiled", reason?: str}. For envelopes dropped part-way
        and destroyed. Their stamps go back to the pool (release, the default), or are marked spoiled for good when the printed
        envelope might still be mailed. A stamp that was never printed is simply released either way."""
        body = body or {}
        if not (body.get("seqs") or body.get("range")):
            raise HTTPException(400, "Say which recipients to reject: seqs or range")
        if body.get("stamp", "release") not in ("release", "spoiled"):
            raise HTTPException(400, "stamp must be 'release' or 'spoiled'")
        recs = guarded(jobs.to_reject, job_id, body.get("seqs"), body.get("range"))
        if body.get("stamp") == "spoiled":
            for r in recs:
                if r["status"] == "printed" and r["stamp_sd"]:
                    ledger.set_status(r["stamp_sd"], "spoiled")
        ledger.release(job_id, [r["stamp_sd"] for r in recs if r["stamp_sd"]])
        return guarded(jobs.mark_rejected, job_id, [r["seq"] for r in recs], str(body.get("reason") or "")[:200])

    return router
