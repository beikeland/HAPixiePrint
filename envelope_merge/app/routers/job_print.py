"""/api/jobs/{id}/print, /approve and /reject: print a job's envelopes (all, a selection or a range, again if one came out
wrong), then let the operator confirm which ones are good (only then are their stamps spent) or reject the ones dropped."""
from fastapi import APIRouter, HTTPException

from core import ipp, printing
from core.jobs import JobError, Jobs
from core.ledger import Ledger, StampError, member_key
from core.people import People


def make_router(jobs: Jobs, ledger: Ledger, people: People, print_config) -> APIRouter:
    """print_config(job, body) -> {template, uri, rotate, safe, settings}, raising HTTPException if something is missing."""
    router = APIRouter(prefix="/api/jobs")

    def guarded(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except KeyError:
            raise HTTPException(404, "No such job or recipient")
        except (JobError, StampError) as e:
            raise HTTPException(400, str(e))

    @router.post("/{job_id}/print")
    def print_job(job_id: int, body: dict = None):
        """body: {seqs?: [recipient numbers], range?: [first, last], plus optional profile/template/printer/rotate/safe/settings}.
        Without seqs or range, prints every recipient not printed yet. Recipients already printed can be selected again to
        reprint them with the same stamp. Stamps stay reserved until approval."""
        body = body or {}
        job = guarded(jobs.get, job_id)
        cfg = print_config(job, body)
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
            try:
                result = printing.print_recipients(cfg, [recs[s]["lines"] for s in seqs],
                                                   [ledger.get(plan["stamps"][s]) for s in seqs], name)
            except ipp.IppError as e:
                raise HTTPException(502, str(e))
            except ValueError as e:
                raise HTTPException(400, str(e))
            if not result["ok"]:
                raise HTTPException(502, f"Printer refused the job: {result.get('status')} {result.get('message')}")
            ok = True
        finally:
            after = jobs.end_print(job_id, plan["seqs"] if ok else [])
        return {"job": after, "printed": plan["seqs"], "printer": result}

    @router.post("/{job_id}/approve")
    def approve(job_id: int, body: dict = None):
        """body: {seqs?: [...], range?: [first, last], all?: true}: say which printed recipients came out right. Their stamps are
        marked used (or just released if the job has mark_on_approve off) and their people records updated."""
        body = body or {}
        if not (body.get("all") or body.get("seqs") or body.get("range")):
            raise HTTPException(400, "Say which recipients to approve: seqs, range, or all: true")
        recs = guarded(jobs.to_approve, job_id, body.get("seqs"), body.get("range"), bool(body.get("all")))
        job = jobs.get(job_id)
        sds = [r["stamp_sd"] for r in recs]
        if job["mark_on_approve"]:
            ledger.commit([(r["stamp_sd"], member_key(r["lines"], r["country"])) for r in recs])
        else:
            ledger.release(job_id, sds)
        for r in recs:
            if "source" in r["extra"]:
                people.remember(r["lines"][0], r["country"], r["extra"].get("source", ""), r["extra"].get("base"), r["lines"])
        return guarded(jobs.mark_approved, job_id, [r["seq"] for r in recs])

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
