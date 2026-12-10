"""/api/jobs: create a durable job from the cleaned address rows, list, inspect, edit recipients, cancel."""
from fastapi import APIRouter, HTTPException

from core.jobs import JobError, Jobs


def make_router(jobs: Jobs, current_rows) -> APIRouter:
    """current_rows() returns the in-memory cleaned rows, used when a create request does not send its own."""
    router = APIRouter(prefix="/api/jobs")

    def guarded(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except KeyError:
            raise HTTPException(404, "No such job or recipient")
        except JobError as e:
            raise HTTPException(400, str(e))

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

    @router.post("/{job_id}/cancel")
    def cancel(job_id: int):
        return guarded(jobs.cancel, job_id)

    return router
