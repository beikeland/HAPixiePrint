"""Approving printed recipients: spend (or release) their stamps and remember the people. Shared by the approve endpoint
and by a scan that approves what it verified."""
from .ledger import member_key


def approve_recipients(jobs, ledger, people, job_id, recs):
    """recs: recipient dicts from Jobs.to_approve. -> the job."""
    job = jobs.get(job_id)
    if job["mark_on_approve"]:
        ledger.commit([(r["stamp_sd"], member_key(r["lines"], r["country"])) for r in recs])
    else:
        ledger.release(job_id, [r["stamp_sd"] for r in recs])
    for r in recs:
        if "source" in r["extra"]:
            people.remember(r["lines"][0], r["country"], r["extra"].get("source", ""), r["extra"].get("base"), r["lines"])
    return jobs.mark_approved(job_id, [r["seq"] for r in recs])
