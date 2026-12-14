"""Durable jobs (SQLite). A job is a snapshot of approved recipient lines plus the settings needed to render and print
them. Stamp reservation, printing and approval build on this; for now jobs can be created, edited while in draft,
inspected and cancelled."""
import json
import sqlite3
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs(
  id INTEGER PRIMARY KEY, type TEXT NOT NULL, status TEXT NOT NULL, title TEXT, notes TEXT, profile_id TEXT,
  weight_g INTEGER DEFAULT 20, mark_on_approve INTEGER DEFAULT 1, created REAL, updated REAL);
CREATE TABLE IF NOT EXISTS job_recipients(
  job_id INTEGER, seq INTEGER, person_id INTEGER, name_lines TEXT, address_lines TEXT, country TEXT,
  stamp_sd TEXT, weight_g INTEGER, status TEXT, notes TEXT, extra TEXT, verified_at REAL,
  PRIMARY KEY(job_id, seq));
"""

TYPES = ("envelope",)
STATUSES = ("draft", "ready", "printing", "awaiting_approval", "completed", "cancelled", "failed")
TRANSITIONS = {
    "draft": {"ready", "cancelled"},
    "ready": {"printing", "cancelled", "failed"},
    "printing": {"awaiting_approval", "ready", "cancelled", "failed"},          # back to ready when nothing got printed
    "awaiting_approval": {"completed", "printing", "cancelled", "failed"},      # printing again = reprint or print the rest
    "completed": set(), "cancelled": set(), "failed": set(),
}
RECIPIENT_STATUSES = ("pending", "rendered", "printed", "approved", "skipped", "rejected")
PRINTABLE = ("pending", "rendered", "printed")      # printed ones can be printed again (a spoiled envelope is simply reprinted)
OUTSTANDING = ("pending", "rendered", "printed")    # recipients that still keep a job from completing
VERIFIABLE = ("printed", "approved")            # recipients whose envelope exists, so a scan of it can be recorded
EDITABLE_RECIPIENT = ("name_lines", "address_lines", "country", "weight_g", "notes", "status")
EXTRA_KEYS = ("source", "base", "review", "n")     # row fields people.remember() and the review table still need


class JobError(ValueError):
    pass


class Jobs:
    def __init__(self, path):
        self.path = str(path)
        with self._c() as c:
            c.executescript(SCHEMA)
            if "verified_at" not in [r[1] for r in c.execute("PRAGMA table_info(job_recipients)")]:     # jobs from before scan verification
                c.execute("ALTER TABLE job_recipients ADD COLUMN verified_at REAL")

    def _c(self):
        c = sqlite3.connect(self.path, timeout=10)
        c.row_factory = sqlite3.Row
        return c

    # -- helpers ---------------------------------------------------------------------------
    @staticmethod
    def _recipient(r):
        d = dict(r)
        for k in ("name_lines", "address_lines", "extra"):
            d[k] = json.loads(d[k]) if d[k] else ([] if k != "extra" else {})
        d["lines"] = d["name_lines"] + d["address_lines"]
        return d

    @staticmethod
    def _row_to_recipient(seq, row, default_weight):
        lines = [l for l in (row.get("lines") or []) if l]
        if not lines:
            raise JobError(f"Row {seq + 1} has no address lines")
        return (seq, row.get("person_id"), json.dumps(lines[:1], ensure_ascii=False),
                json.dumps(lines[1:], ensure_ascii=False), (row.get("country") or "").upper(), None,
                row.get("weight") or default_weight, "pending", row.get("notes") or "",
                json.dumps({k: row[k] for k in EXTRA_KEYS if k in row}, ensure_ascii=False))

    def _require(self, c, job_id):
        j = c.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not j:
            raise KeyError(job_id)
        return j

    # -- create / read ---------------------------------------------------------------------
    def create(self, rows, type="envelope", title="", notes="", profile_id=None, weight_g=20, mark_on_approve=True):
        if type not in TYPES:
            raise JobError(f"Unknown job type '{type}'")
        if not rows:
            raise JobError("A job needs at least one recipient")
        now = time.time()
        recs = [self._row_to_recipient(i, r, weight_g) for i, r in enumerate(rows)]
        with self._c() as c:
            cur = c.execute("INSERT INTO jobs(type,status,title,notes,profile_id,weight_g,mark_on_approve,created,updated) "
                            "VALUES (?,?,?,?,?,?,?,?,?)",
                            (type, "draft", title, notes, profile_id, weight_g, int(bool(mark_on_approve)), now, now))
            jid = cur.lastrowid
            c.executemany("INSERT INTO job_recipients(job_id,seq,person_id,name_lines,address_lines,country,stamp_sd,"
                          "weight_g,status,notes,extra) VALUES (?,?,?,?,?,?,?,?,?,?,?)", [(jid, *r) for r in recs])
        return self.get(jid)

    def list(self):
        with self._c() as c:
            return [dict(r) for r in c.execute(
                "SELECT j.*, (SELECT COUNT(*) FROM job_recipients r WHERE r.job_id=j.id) AS recipients "
                "FROM jobs j ORDER BY j.updated DESC")]

    def get(self, job_id):
        with self._c() as c:
            j = dict(self._require(c, job_id))
            j["recipients"] = [self._recipient(r) for r in c.execute(
                "SELECT * FROM job_recipients WHERE job_id=? ORDER BY seq", (job_id,))]
        j["mark_on_approve"] = bool(j["mark_on_approve"])
        return j

    # -- edit ------------------------------------------------------------------------------
    def update_recipient(self, job_id, seq, fields):
        fields = {k: v for k, v in fields.items() if k in EDITABLE_RECIPIENT}
        if "status" in fields and fields["status"] not in ("pending", "skipped"):
            raise JobError("Only 'pending' or 'skipped' can be set by hand")
        for k in ("name_lines", "address_lines"):
            if k in fields:
                fields[k] = json.dumps([str(l) for l in fields[k] if str(l).strip()], ensure_ascii=False)
        if "country" in fields:
            fields["country"] = (fields["country"] or "").upper()
        with self._c() as c:
            if self._require(c, job_id)["status"] != "draft":
                raise JobError("Recipients can only be edited while the job is in draft")
            if not c.execute("SELECT 1 FROM job_recipients WHERE job_id=? AND seq=?", (job_id, seq)).fetchone():
                raise KeyError((job_id, seq))
            if fields:
                c.execute(f"UPDATE job_recipients SET {','.join(k + '=?' for k in fields)} WHERE job_id=? AND seq=?",
                          (*fields.values(), job_id, seq))
                c.execute("UPDATE jobs SET updated=? WHERE id=?", (time.time(), job_id))
        return self.get(job_id)

    # -- state machine ---------------------------------------------------------------------
    def transition(self, job_id, status):
        if status not in STATUSES:
            raise JobError(f"Unknown status '{status}'")
        with self._c() as c:
            cur = self._require(c, job_id)["status"]
            if status not in TRANSITIONS[cur]:
                raise JobError(f"A {cur} job cannot become {status}")
            c.execute("UPDATE jobs SET status=?, updated=? WHERE id=?", (status, time.time(), job_id))
        return self.get(job_id)

    def cancel(self, job_id):
        """Cancel and forget the stamp choices; the caller releases the ledger reservation."""
        with self._c() as c:
            cur = self._require(c, job_id)["status"]
            if "cancelled" not in TRANSITIONS[cur]:
                raise JobError(f"A {cur} job cannot become cancelled")
            c.execute("UPDATE jobs SET status='cancelled', updated=? WHERE id=?", (time.time(), job_id))
            c.execute("UPDATE job_recipients SET stamp_sd=NULL WHERE job_id=? AND status NOT IN ('approved','rejected')", (job_id,))
        return self.get(job_id)

    def mark_ready(self, job_id, assignments):
        """draft -> ready, recording the reserved stamp of each recipient. assignments: {seq: sd}."""
        with self._c() as c:
            cur = self._require(c, job_id)["status"]
            if cur != "draft":
                raise JobError(f"Only a draft job can reserve stamps (this one is {cur})")
            c.executemany("UPDATE job_recipients SET stamp_sd=? WHERE job_id=? AND seq=?",
                          [(sd, job_id, seq) for seq, sd in assignments.items()])
            c.execute("UPDATE jobs SET status='ready', updated=? WHERE id=?", (time.time(), job_id))
        return self.get(job_id)

    def assign_stamps(self, job_id, assignments):
        """Give stamps to pending recipients that have none, on a job that is ready or awaiting approval. assignments: {seq: sd}."""
        with self._c() as c:
            cur = self._require(c, job_id)["status"]
            if cur not in ("ready", "awaiting_approval"):
                raise JobError(f"Stamps can only be added to a job that is ready or awaiting approval (this one is {cur})")
            c.executemany("UPDATE job_recipients SET stamp_sd=? WHERE job_id=? AND seq=? AND status='pending' AND stamp_sd IS NULL",
                          [(sd, job_id, seq) for seq, sd in assignments.items()])
            c.execute("UPDATE jobs SET updated=? WHERE id=?", (time.time(), job_id))
        return self.get(job_id)

    # -- print and approve ------------------------------------------------------------------
    @staticmethod
    def _bounds(rng):
        if rng is None:
            return None
        try:
            lo, hi = int(rng[0]), int(rng[1])
        except (TypeError, ValueError, IndexError):
            raise JobError("range must be [first, last] recipient numbers")
        if lo > hi:
            raise JobError("range must be [first, last] with first <= last")
        return lo, hi

    def begin_print(self, job_id, seqs=None, rng=None):
        """Pick the recipients to print and put the job in 'printing' (only one print at a time per job).
        seqs: exact recipients (each must be printable); range: [first, last] recipient numbers, silently passing over
        skipped and approved ones; neither: every pending recipient that has a stamp (the others stay pending).
        -> {'seqs': [...], 'stamps': {seq: sd}}."""
        bounds = self._bounds(rng)
        with self._c() as c:
            status = self._require(c, job_id)["status"]
            if status not in ("ready", "awaiting_approval"):
                raise JobError(f"A {status} job cannot be printed")
            recs = {r["seq"]: dict(r) for r in c.execute(
                "SELECT seq, status, stamp_sd FROM job_recipients WHERE job_id=?", (job_id,))}
            if seqs is None and bounds is None:
                chosen = {s for s, r in recs.items() if r["status"] == "pending" and r["stamp_sd"]}      # those without a stamp stay pending
            else:
                chosen = set()
                for s in seqs or []:
                    if s not in recs:
                        raise KeyError((job_id, s))
                    if recs[s]["status"] not in PRINTABLE:
                        raise JobError(f"Recipient {s} is {recs[s]['status']} and cannot be printed")
                    chosen.add(s)
                if bounds:
                    chosen |= {s for s, r in recs.items() if bounds[0] <= s <= bounds[1] and r["status"] in PRINTABLE}
            if not chosen:
                raise JobError("Nothing to print")
            if any(not recs[s]["stamp_sd"] for s in chosen):
                raise JobError("Some recipients have no reserved stamp")
            cur = c.execute("UPDATE jobs SET status='printing', updated=? WHERE id=? AND status IN ('ready','awaiting_approval')",
                            (time.time(), job_id))
            if cur.rowcount != 1:
                raise JobError("This job is already printing")
            return {"seqs": sorted(chosen), "stamps": {s: recs[s]["stamp_sd"] for s in sorted(chosen)}}

    def end_print(self, job_id, printed=()):
        """Record the outcome: the recipients the printer accepted become 'printed'. The job goes to awaiting_approval if
        anything has been printed so far, otherwise back to ready."""
        with self._c() as c:
            if printed:
                c.executemany("UPDATE job_recipients SET status='printed' WHERE job_id=? AND seq=? AND status IN ('pending','rendered','printed')",
                              [(job_id, s) for s in printed])
            any_printed = c.execute("SELECT COUNT(*) FROM job_recipients WHERE job_id=? AND status IN ('printed','approved')",
                                    (job_id,)).fetchone()[0]
            c.execute("UPDATE jobs SET status=?, updated=? WHERE id=? AND status='printing'",
                      ("awaiting_approval" if any_printed else "ready", time.time(), job_id))
        return self.get(job_id)

    def to_approve(self, job_id, seqs=None, rng=None, everything=False):
        """Printed recipients the operator confirms. seqs must all be printed; a range passes over the others.
        -> the recipient dicts (as in get())."""
        bounds = self._bounds(rng)
        job = self.get(job_id)
        if job["status"] != "awaiting_approval":
            raise JobError(f"Only a job awaiting approval can be approved (this one is {job['status']})")
        recs = {r["seq"]: r for r in job["recipients"]}
        chosen = set()
        if everything:
            chosen |= {s for s, r in recs.items() if r["status"] == "printed"}
        for s in seqs or []:
            if s not in recs:
                raise KeyError((job_id, s))
            if recs[s]["status"] == "approved":
                continue
            if recs[s]["status"] != "printed":
                raise JobError(f"Recipient {s} is {recs[s]['status']}, not printed")
            chosen.add(s)
        if bounds:
            chosen |= {s for s, r in recs.items() if bounds[0] <= s <= bounds[1] and r["status"] == "printed"}
        if not chosen:
            raise JobError("No printed recipients to approve")
        return [recs[s] for s in sorted(chosen)]

    def mark_approved(self, job_id, seqs):
        """Recipients -> approved; the job completes once none is left outstanding."""
        with self._c() as c:
            c.executemany("UPDATE job_recipients SET status='approved' WHERE job_id=? AND seq=? AND status='printed'",
                          [(job_id, s) for s in seqs])
            left = c.execute("SELECT COUNT(*) FROM job_recipients WHERE job_id=? AND status IN ('pending','rendered','printed')",
                             (job_id,)).fetchone()[0]
            c.execute("UPDATE jobs SET status=?, updated=? WHERE id=? AND status='awaiting_approval'",
                      ("awaiting_approval" if left else "completed", time.time(), job_id))
        return self.get(job_id)

    # -- reject -----------------------------------------------------------------------------
    def to_reject(self, job_id, seqs=None, rng=None):
        """Recipients dropped part-way (envelope destroyed or no longer wanted). Allowed while the job is ready or awaiting
        approval, for recipients not yet approved. seqs must all qualify; a range passes over the others.
        -> the recipient dicts (as in get())."""
        bounds = self._bounds(rng)
        job = self.get(job_id)
        if job["status"] not in ("ready", "awaiting_approval"):
            raise JobError(f"Recipients can only be rejected while a job is ready or awaiting approval (this one is {job['status']})")
        recs = {r["seq"]: r for r in job["recipients"]}
        chosen = set()
        for s in seqs or []:
            if s not in recs:
                raise KeyError((job_id, s))
            if recs[s]["status"] not in OUTSTANDING:
                raise JobError(f"Recipient {s} is {recs[s]['status']} and cannot be rejected")
            chosen.add(s)
        if bounds:
            chosen |= {s for s, r in recs.items() if bounds[0] <= s <= bounds[1] and r["status"] in OUTSTANDING}
        if not chosen:
            raise JobError("No recipients to reject")
        return [recs[s] for s in sorted(chosen)]

    def mark_rejected(self, job_id, seqs, reason=""):
        """Recipients -> rejected. One that was printed keeps its stamp id as a record of what is on the destroyed envelope;
        one never printed forgets its stamp. When nobody is outstanding any more the job completes (something was approved)
        or is cancelled (nothing was)."""
        with self._c() as c:
            for s in seqs:
                c.execute("UPDATE job_recipients SET stamp_sd=CASE WHEN status='printed' THEN stamp_sd ELSE NULL END, status='rejected', "
                          "notes=CASE WHEN ?='' THEN notes ELSE ? END WHERE job_id=? AND seq=? AND status IN ('pending','rendered','printed')",
                          (reason, reason, job_id, s))
            left = c.execute("SELECT COUNT(*) FROM job_recipients WHERE job_id=? AND status IN ('pending','rendered','printed')",
                             (job_id,)).fetchone()[0]
            if not left:
                approved = c.execute("SELECT COUNT(*) FROM job_recipients WHERE job_id=? AND status='approved'", (job_id,)).fetchone()[0]
                c.execute("UPDATE jobs SET status=?, updated=? WHERE id=? AND status IN ('ready','awaiting_approval')",
                          ("completed" if approved else "cancelled", time.time(), job_id))
            else:
                c.execute("UPDATE jobs SET updated=? WHERE id=?", (time.time(), job_id))
        return self.get(job_id)

    # -- scan verification --------------------------------------------------------------------
    def mark_verified(self, job_id, seq):
        """Record that the printed envelope of this recipient was scanned and carries the right stamp. Only the first scan
        sets the time. -> True if this scan is the first one."""
        with self._c() as c:
            cur = c.execute("UPDATE job_recipients SET verified_at=? WHERE job_id=? AND seq=? AND verified_at IS NULL",
                            (time.time(), job_id, seq))
            return cur.rowcount == 1

    def verification(self, job_id):
        """Who has been verified: {verified: [{seq, name, verified_at}], waiting: [seq], total} over the recipients that were
        printed (and not rejected), i.e. the envelopes that exist."""
        job = self.get(job_id)
        live = [r for r in job["recipients"] if r["status"] in VERIFIABLE]
        return {"verified": [{"seq": r["seq"], "name": r["name_lines"][0] if r["name_lines"] else "", "verified_at": r["verified_at"]}
                             for r in live if r["verified_at"]],
                "waiting": [r["seq"] for r in live if not r["verified_at"]], "total": len(live)}
