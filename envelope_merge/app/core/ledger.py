"""Persistent stamp ledger (SQLite). Stamps arrive in batches (one upload = one purchase); the country a design is
for is decided per batch, because the same artwork may be bought for different countries on different occasions."""
import json
import sqlite3
import time
from datetime import date, timedelta

from . import matrix

SCHEMA = """
CREATE TABLE IF NOT EXISTS arts(id INTEGER PRIMARY KEY, hash TEXT UNIQUE);
CREATE TABLE IF NOT EXISTS batches(id INTEGER PRIMARY KEY, label TEXT, filename TEXT, uploaded REAL);
CREATE TABLE IF NOT EXISTS stamps(sd TEXT PRIMARY KEY, batch_id INTEGER, art_id INTEGER, weight INTEGER, validity TEXT,
  status TEXT DEFAULT 'available', used_for TEXT, used_at REAL, png BLOB, w INTEGER, h INTEGER, added REAL,
  reserved_job_id INTEGER, dm_bytes BLOB, dm_info TEXT);
CREATE TABLE IF NOT EXISTS pairs(country TEXT, batch_id INTEGER, art_id INTEGER, PRIMARY KEY(country, batch_id, art_id));
"""
STATUSES = ("available", "used", "spoiled")
REPRINT_WINDOW = 12 * 3600
DEFAULT_WEIGHT = 20          # stamps whose weight limit could not be read are treated as 20 g


class StampError(ValueError):
    pass


def _pick(avail, pairs, taken, country, need, auto):
    """Lightest free stamp that is heavy enough and whose (batch, design) is paired with the country (any, if auto)."""
    for s in avail:
        if s["sd"] not in taken and s["weight"] >= need and (auto or (s["batch_id"], s["art_id"]) in pairs.get(country, ())):
            return s
    return None


def _dm_pack(rec):
    """Matrix record -> (payload bytes, JSON of the rest); '{}' marks a stamp examined without finding one."""
    if not rec:
        return None, "{}"
    return rec["bytes"], json.dumps({k: v for k, v in rec.items() if k != "bytes"})


def _dm_unpack(blob, info):
    if blob is None:
        return None
    d = json.loads(info or "{}")
    d["bytes"] = bytes(blob)
    d["vector"] = all(k in d for k in ("version", "k", "flip", "rect"))
    return d


def member_key(lines, country):
    return f"{(lines[0] if lines else '').strip().lower()}|{(country or '').upper()}"


class Ledger:
    def __init__(self, path):
        self.path = str(path)
        with self._c() as c:
            tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            old_pairs = "pairs" in tables and "batch_id" not in [r[1] for r in c.execute("PRAGMA table_info(pairs)")]
            if old_pairs:                                    # ledgers from before batches existed
                c.execute("ALTER TABLE pairs RENAME TO pairs_old")
            c.executescript(SCHEMA)
            cols = [r[1] for r in c.execute("PRAGMA table_info(stamps)")]
            if "weight" not in cols:
                c.execute("ALTER TABLE stamps ADD COLUMN weight INTEGER")
            if "batch_id" not in cols:
                c.execute("ALTER TABLE stamps ADD COLUMN batch_id INTEGER")
            if "reserved_job_id" not in cols:
                c.execute("ALTER TABLE stamps ADD COLUMN reserved_job_id INTEGER")
            for col, kind in (("dm_bytes", "BLOB"), ("dm_info", "TEXT")):
                if col not in cols:
                    c.execute(f"ALTER TABLE stamps ADD COLUMN {col} {kind}")
            c.execute("CREATE INDEX IF NOT EXISTS stamps_reserved ON stamps(reserved_job_id)")
            if c.execute("SELECT COUNT(*) FROM stamps WHERE batch_id IS NULL").fetchone()[0]:
                c.execute("INSERT OR IGNORE INTO batches(id, label, filename, uploaded) VALUES (1, 'Earlier uploads', '', ?)", (time.time(),))
                c.execute("UPDATE stamps SET batch_id=1 WHERE batch_id IS NULL")
            if old_pairs:
                c.execute("INSERT OR IGNORE INTO pairs SELECT country, 1, art_id FROM pairs_old")
                c.execute("DROP TABLE pairs_old")

    def _c(self):
        c = sqlite3.connect(self.path, timeout=10)
        c.row_factory = sqlite3.Row
        return c

    # -- intake ----------------------------------------------------------------------------
    def add_stamps(self, stamps, filename=""):
        """stamps: dicts with sd, art (hash), weight, validity (ISO or None), png, w, h.
        Stamps already in the ledger are skipped; the new ones become one batch. -> (new, already_known, batch_id|None)."""
        new = seen = 0
        batch_id = None
        with self._c() as c:
            for s in stamps:
                if c.execute("SELECT 1 FROM stamps WHERE sd=?", (s["sd"],)).fetchone():
                    seen += 1; continue
                if batch_id is None:
                    n = c.execute("SELECT COUNT(*) FROM batches").fetchone()[0] + 1
                    stamp_day = time.strftime("%-d %b %Y")
                    label = f"Batch {n}: {filename or 'upload'} ({stamp_day})"
                    batch_id = c.execute("INSERT INTO batches(label, filename, uploaded) VALUES (?,?,?)", (label, filename, time.time())).lastrowid
                c.execute("INSERT OR IGNORE INTO arts(hash) VALUES (?)", (s["art"],))
                art_id = c.execute("SELECT id FROM arts WHERE hash=?", (s["art"],)).fetchone()[0]
                blob, info = _dm_pack(s["dm"]) if "dm" in s else (None, None)     # no 'dm' key: not examined yet
                c.execute("INSERT INTO stamps(sd, batch_id, art_id, weight, validity, png, w, h, added, dm_bytes, dm_info) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                          (s["sd"], batch_id, art_id, s.get("weight"), s.get("validity"), s["png"], s["w"], s["h"], time.time(), blob, info))
                new += 1
        return new, seen, batch_id

    def rename_batch(self, batch_id, label):
        with self._c() as c:
            c.execute("UPDATE batches SET label=? WHERE id=?", (label.strip()[:80], batch_id))

    # -- views ------------------------------------------------------------------------------
    def batches(self):
        out = []
        with self._c() as c:
            for b in c.execute("SELECT * FROM batches ORDER BY id"):
                designs = []
                for a in c.execute("SELECT DISTINCT art_id FROM stamps WHERE batch_id=? ORDER BY art_id", (b["id"],)):
                    aid = a[0]
                    n = {r[0]: r[1] for r in c.execute("SELECT status, COUNT(*) FROM stamps WHERE batch_id=? AND art_id=? GROUP BY status", (b["id"], aid))}
                    wts = {str(r[0]): r[1] for r in c.execute(
                        "SELECT COALESCE(weight, ?) AS wt, COUNT(*) FROM stamps WHERE batch_id=? AND art_id=? AND status='available' GROUP BY wt ORDER BY wt",
                        (DEFAULT_WEIGHT, b["id"], aid))}
                    countries = [r[0] for r in c.execute("SELECT country FROM pairs WHERE batch_id=? AND art_id=? ORDER BY country", (b["id"], aid))]
                    reserved = c.execute("SELECT COUNT(*) FROM stamps WHERE batch_id=? AND art_id=? AND status='available' AND reserved_job_id IS NOT NULL",
                                         (b["id"], aid)).fetchone()[0]
                    designs.append({"art": aid, "weights": wts, "countries": countries, "reserved": reserved, **{s: n.get(s, 0) for s in STATUSES}})
                out.append({"id": b["id"], "label": b["label"], "filename": b["filename"], "uploaded": b["uploaded"],
                            "available": sum(d["available"] for d in designs), "designs": designs})
        return out

    def stamps(self):
        with self._c() as c:
            return [dict(r) for r in c.execute(
                "SELECT sd, batch_id, art_id, COALESCE(weight, 20) AS weight, validity, status, used_for, used_at, reserved_job_id FROM stamps ORDER BY rowid")]

    def png(self, sd=None, batch_id=None, art_id=None):
        with self._c() as c:
            if sd:
                r = c.execute("SELECT png FROM stamps WHERE sd=?", (sd,)).fetchone()
            else:
                r = c.execute("SELECT png FROM stamps WHERE batch_id=? AND art_id=? ORDER BY status='available' DESC, rowid LIMIT 1", (batch_id, art_id)).fetchone()
            return r[0] if r else None

    def get(self, sd):
        """The stamp for rendering: crop, size, and 'dm' (its Data Matrix record, or None). Stamps stored before matrices were
        kept are examined here once, from their stored crop."""
        with self._c() as c:
            r = c.execute("SELECT sd, batch_id, art_id, COALESCE(weight, 20) AS weight, png, w, h, validity, dm_bytes, dm_info "
                          "FROM stamps WHERE sd=?", (sd,)).fetchone()
            if not r:
                return None
            d = dict(r)
            blob, info = d.pop("dm_bytes"), d.pop("dm_info")
            if info is None:
                try:
                    rec = matrix.from_png(d["png"])
                except Exception:                            # noqa: BLE001
                    rec = None
                blob, info = _dm_pack(rec)
                c.execute("UPDATE stamps SET dm_bytes=?, dm_info=? WHERE sd=?", (blob, info, sd))
            d["dm"] = _dm_unpack(blob, info)
            return d

    def find_by_payload(self, payload):
        """The stamp whose Data Matrix payload is exactly these bytes, or None. Only stamps whose matrix is already stored are found."""
        with self._c() as c:
            r = c.execute("SELECT sd FROM stamps WHERE dm_bytes=?", (sqlite3.Binary(payload),)).fetchone()
            return r[0] if r else None

    def expiring(self, days=60):
        limit = (date.today() + timedelta(days=days)).isoformat()
        with self._c() as c:
            return [dict(r) for r in c.execute(
                "SELECT sd, batch_id, art_id, validity FROM stamps WHERE status='available' AND validity IS NOT NULL AND validity<=? ORDER BY validity", (limit,))]

    # -- pairing and status -----------------------------------------------------------------
    def pair(self, country, batch_id, art_id, on=True):
        with self._c() as c:
            if on:
                c.execute("INSERT OR IGNORE INTO pairs VALUES (?,?,?)", (country.upper(), batch_id, art_id))
            else:
                c.execute("DELETE FROM pairs WHERE country=? AND batch_id=? AND art_id=?", (country.upper(), batch_id, art_id))

    def set_status(self, sd, status, used_for=None):
        if status not in STATUSES:
            raise ValueError("status must be one of " + ", ".join(STATUSES))
        with self._c() as c:
            c.execute("UPDATE stamps SET status=?, used_for=?, used_at=? WHERE sd=?",
                      (status, used_for if status == "used" else None, time.time() if status == "used" else None, sd))

    def commit(self, assignments):
        """assignments: [(sd, member_key)] -> mark used."""
        with self._c() as c:
            for sd, key in assignments:
                c.execute("UPDATE stamps SET status='used', used_for=?, used_at=?, reserved_job_id=NULL WHERE sd=?", (key, time.time(), sd))

    # -- allocation -------------------------------------------------------------------------
    def plan(self, rows, auto=False, reuse=False):
        """rows: [{lines, country, weight}] -> per row {sd, batch_id, art_id, weight, reprint} or None. Nothing is committed."""
        with self._c() as c:
            pairs = {}
            for r in c.execute("SELECT country, batch_id, art_id FROM pairs"):
                pairs.setdefault(r["country"], set()).add((r["batch_id"], r["art_id"]))
            avail = [dict(r) for r in c.execute(
                "SELECT sd, batch_id, art_id, COALESCE(weight, 20) AS weight FROM stamps WHERE status='available' AND reserved_job_id IS NULL "
                "ORDER BY COALESCE(weight, 20), validity IS NULL, validity, rowid")]
            recent = {r["used_for"]: dict(r) for r in c.execute(
                "SELECT sd, batch_id, art_id, used_for FROM stamps WHERE status='used' AND used_at>? ORDER BY used_at",
                (time.time() - REPRINT_WINDOW,))}
        taken, out = set(), []
        for row in rows:
            country = (row.get("country") or "").upper()
            key = member_key(row.get("lines", []), country)
            if reuse and key in recent:
                p = recent[key]
                out.append({"sd": p["sd"], "batch_id": p["batch_id"], "art_id": p["art_id"], "weight": None, "reprint": True}); continue
            need = int(row.get("weight") or DEFAULT_WEIGHT)
            ok = _pick(avail, pairs, taken, country, need, auto)     # lightest first: the smallest stamp that is heavy enough wins
            if ok:
                taken.add(ok["sd"])
                out.append({"sd": ok["sd"], "batch_id": ok["batch_id"], "art_id": ok["art_id"], "weight": ok["weight"], "reprint": False})
            else:
                out.append(None)
        return out

    # -- job reservation --------------------------------------------------------------------
    def plan_job(self, rows, job_id, overrides=None, auto=False):
        """Propose a concrete stamp for every row of a job. Nothing is reserved.
        rows: [{lines, country, weight}]; overrides: {row index: sd} chosen by the operator, honoured whatever the
        pairing says. Stamps held by other jobs are never offered; this job's own reservations count as free.
        -> per row {sd, batch_id, art_id, weight, paired, override} or None (no stamp available).
        A design may be paired with several countries, and a country with several designs and batches; weight only
        sets a minimum, so one job can mix designs, batches and weights."""
        overrides = overrides or {}
        with self._c() as c:
            pairs = {}
            for r in c.execute("SELECT country, batch_id, art_id FROM pairs"):
                pairs.setdefault(r["country"], set()).add((r["batch_id"], r["art_id"]))
            avail = [dict(r) for r in c.execute(
                "SELECT sd, batch_id, art_id, COALESCE(weight, 20) AS weight FROM stamps WHERE status='available' "
                "AND (reserved_job_id IS NULL OR reserved_job_id=?) ORDER BY COALESCE(weight, 20), validity IS NULL, validity, rowid",
                (job_id,))]
        by_sd = {s["sd"]: s for s in avail}
        taken, out = set(), [None] * len(rows)

        def entry(s, country, override):
            return {"sd": s["sd"], "batch_id": s["batch_id"], "art_id": s["art_id"], "weight": s["weight"],
                    "paired": (s["batch_id"], s["art_id"]) in pairs.get(country, ()), "override": override}

        for i, sd in overrides.items():                      # operator's choices first, so automatic picks avoid them
            if not 0 <= i < len(rows):
                raise StampError(f"No recipient {i} to assign a stamp to")
            s = by_sd.get(sd)
            if not s or sd in taken:
                raise StampError(f"Stamp {sd} is not available")
            need = int(rows[i].get("weight") or DEFAULT_WEIGHT)
            if s["weight"] < need:
                raise StampError(f"Stamp {sd} covers {s['weight']} g but recipient {i + 1} needs {need} g")
            taken.add(sd)
            out[i] = entry(s, (rows[i].get("country") or "").upper(), True)
        for i, row in enumerate(rows):
            if out[i] is not None:
                continue
            country = (row.get("country") or "").upper()
            ok = _pick(avail, pairs, taken, country, int(row.get("weight") or DEFAULT_WEIGHT), auto)
            if ok:
                taken.add(ok["sd"])
                out[i] = entry(ok, country, False)
        return out

    def reserve(self, job_id, sds):
        """Hold these stamps for the job, all or nothing. Fails if any is used, spoiled or held by another job."""
        with self._c() as c:
            for sd in sds:
                cur = c.execute("UPDATE stamps SET reserved_job_id=? WHERE sd=? AND status='available' "
                                "AND (reserved_job_id IS NULL OR reserved_job_id=?)", (job_id, sd, job_id))
                if cur.rowcount != 1:
                    raise StampError(f"Stamp {sd} is no longer available")          # leaving the block rolls back the rest

    def release(self, job_id, sds=None):
        """Free the stamps held by the job, or only the given ones (safe to call more than once). -> number released."""
        with self._c() as c:
            if sds is None:
                return c.execute("UPDATE stamps SET reserved_job_id=NULL WHERE reserved_job_id=?", (job_id,)).rowcount
            return sum(c.execute("UPDATE stamps SET reserved_job_id=NULL WHERE reserved_job_id=? AND sd=?", (job_id, sd)).rowcount
                       for sd in sds)

    def reserved_for(self, job_id):
        """Stamps the job holds that can still be used (a stamp marked spoiled or used meanwhile no longer counts)."""
        with self._c() as c:
            return {r[0] for r in c.execute("SELECT sd FROM stamps WHERE reserved_job_id=? AND status='available'", (job_id,))}
