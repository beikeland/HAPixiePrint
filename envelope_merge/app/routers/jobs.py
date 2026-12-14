"""/api/jobs: create a durable job from the cleaned address rows, list, inspect, edit recipients, plan and reserve
stamps, cancel."""
from fastapi import APIRouter, HTTPException

from core.jobs import JobError, Jobs
from core.ledger import Ledger, StampError


def make_router(jobs: Jobs, ledger: Ledger, current_rows) -> APIRouter:
    """current_rows() returns the in-memory cleaned rows, used when a create request does not send its own."""
    router = APIRouter(prefix="/api/jobs")

    def guarded(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except KeyError:
            raise HTTPException(404, "No such job or recipient")
        except (JobError, StampError) as e:
            raise HTTPException(400, str(e))

    def stamp_plan(job, body, unstamped_only=False):
        """Plan a stamp for every recipient still to be mailed (or, with unstamped_only, for the pending ones that have none yet:
        the stamps the job already holds then count as taken). -> plan entries, one per recipient planned."""
        if unstamped_only:
            live = [r for r in job["recipients"] if r["status"] == "pending" and not r["stamp_sd"]]
        else:
            live = [r for r in job["recipients"] if r["status"] != "skipped"]
        rows = [{"lines": r["lines"], "country": r["country"], "weight": r["weight_g"]} for r in live]
        index = {r["seq"]: i for i, r in enumerate(live)}
        try:
            over = {index[int(seq)]: sd for seq, sd in (body.get("overrides") or {}).items()}
        except (KeyError, ValueError):
            raise HTTPException(400, "overrides must map the number of a recipient still to be mailed to a stamp id")
        found = guarded(ledger.plan_job, rows, 0 if unstamped_only else job["id"], over, bool(body.get("auto")))
        entries = [{"seq": r["seq"], "name": r["name_lines"][0] if r["name_lines"] else "", "country": r["country"],
                    "weight_g": r["weight_g"], "stamp": p} for r, p in zip(live, found)]
        return entries

    @router.post("")
    def create(body: dict):
        rows = body.get("rows") or current_rows()
        return guarded(jobs.create, rows, type=body.get("type", "envelope"), title=body.get("title", ""),
                       notes=body.get("notes", ""), profile_id=body.get("profile_id"),
                       weight_g=body.get("weight_g") or 20, mark_on_approve=body.get("mark_on_approve", True))

    @router.get("")
    def list_jobs():
        return jobs.list()

    @router.get("/{job_id}")
    def get(job_id: int):
        return guarded(jobs.get, job_id)

    @router.patch("/{job_id}/recipients/{seq}")
    def edit_recipient(job_id: int, seq: int, body: dict):
        return guarded(jobs.update_recipient, job_id, seq, body)

    @router.post("/{job_id}/stamps/plan")
    def plan_stamps(job_id: int, body: dict = None):
        """Proposal only: nothing is reserved. body: {auto?: bool, overrides?: {recipient seq: stamp sd}}."""
        job = guarded(jobs.get, job_id)
        entries = stamp_plan(job, body or {})
        short = [e["seq"] for e in entries if e["stamp"] is None]
        return {"plan": entries, "shortfall": short, "ok": bool(entries) and not short}

    @router.post("/{job_id}/reserve")
    def reserve(job_id: int, body: dict = None):
        """Reserve the planned stamps and move the job to ready, or change nothing and list who has no stamp.
        With partial: true the recipients that find no stamp stay pending without one while the others are reserved (it fails
        only when nobody gets a stamp). On a job that is already ready or awaiting approval, partial: true reserves stamps for
        its pending recipients that still have none."""
        body = body or {}
        job = guarded(jobs.get, job_id)
        partial, later = bool(body.get("partial")), job["status"] in ("ready", "awaiting_approval")
        if job["status"] != "draft" and not (partial and later):
            raise HTTPException(400, f"Only a draft job can reserve stamps (this one is {job['status']})")
        entries = stamp_plan(job, body, unstamped_only=later)
        if not entries:
            raise HTTPException(400, "No pending recipient is waiting for a stamp" if later else "Every recipient is skipped; nothing to mail")
        short = [e for e in entries if e["stamp"] is None]
        got = [e for e in entries if e["stamp"] is not None]
        if short and not (partial and got):
            raise HTTPException(409, {"message": "Not enough stamps for every recipient; skip them or add stamps",
                                      "shortfall": [{k: e[k] for k in ("seq", "name", "country", "weight_g")} for e in short]})
        sds = [e["stamp"]["sd"] for e in got]
        guarded(ledger.reserve, job_id, sds)
        try:
            assignments = {e["seq"]: e["stamp"]["sd"] for e in got}
            return guarded(jobs.assign_stamps if later else jobs.mark_ready, job_id, assignments)
        except Exception:
            ledger.release(job_id, sds)
            raise

    @router.post("/{job_id}/cancel")
    def cancel(job_id: int):
        job = guarded(jobs.cancel, job_id)
        ledger.release(job_id)
        return job

    return router
