"""People store: remembers past addresses (source text, cleaner output, your approved lines), recognises people in a
new list loosely, and merges changed addresses three-way (git style: base = old cleaner output, mine = what you
approved, theirs = new cleaner output; the new text wins conflicts)."""
import csv, difflib, io, json, re, sqlite3, time, unicodedata

from rapidfuzz import fuzz

SCHEMA = """
CREATE TABLE IF NOT EXISTS people(id INTEGER PRIMARY KEY, key TEXT, name TEXT, country TEXT, source TEXT,
  base TEXT, approved TEXT, pc TEXT, hn TEXT, last_mailed REAL, updated REAL);
CREATE TABLE IF NOT EXISTS aliases(key TEXT PRIMARY KEY, person_id INTEGER);
CREATE INDEX IF NOT EXISTS people_key ON people(key);
"""
POSTCODE = re.compile(r"\b(?:[A-Z]{1,2}\d[A-Z\d]?\s?\d[A-Z]{2}|[A-Z]\d[A-Z]\s?\d[A-Z]\d|\d{4}\s?[A-Z]{2}|\d{4,5}(?:-\d{4})?)\b", re.I)
FUZZY_MIN = 80


def name_key(name):
    """Case, accents, punctuation and word order do not matter: 'Steven (Kim) Cole' ~ 'cole kim steven'."""
    s = unicodedata.normalize("NFKD", name or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    return " ".join(sorted(re.findall(r"[a-z0-9]+", s)))


def norm_source(text):
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def addr_keys(lines):
    """(postcode without spaces, first house number) from address lines (skips the name and the country line)."""
    body = lines[1:-1] if len(lines) > 2 else lines[1:]
    pc = hn = ""
    for l in body:
        m = POSTCODE.search(l)
        if m:
            pc = re.sub(r"\s", "", m[0]).upper()
    for l in body[:2]:
        m = re.search(r"\b\d+[A-Za-z]?\b", l)
        if m and m[0] != pc:
            hn = m[0].upper(); break
    return pc, hn


def three_way(base, mine, theirs):
    """-> hunks [{kind: same|theirs|mine|conflict, base, mine, theirs}] (line-level diff3).
    Edits that only touch neighbouring lines merge cleanly; overlapping edits from both sides are conflicts."""
    def edits(side, other):
        return [(i1, i2, other[j1:j2], side) for tag, i1, i2, j1, j2 in
                difflib.SequenceMatcher(None, base, other, autojunk=False).get_opcodes() if tag != "equal"]
    eds = sorted(edits("m", mine) + edits("t", theirs), key=lambda e: (e[0], e[1] > e[0]))
    groups = []
    for e in eds:
        g = groups[-1] if groups else None
        if g and (e[0] < g["end"] or (e[0] == g["end"] == g["start"] and e[1] == e[0])):
            g["edits"].append(e); g["end"] = max(g["end"], e[1])
        else:
            groups.append({"start": e[0], "end": e[1], "edits": [e]})

    def build(g, side):
        out, p = [], g["start"]
        for i1, i2, lines, s in g["edits"]:
            if s == side:
                out += base[p:i1] + lines; p = i2
        return out + base[p:g["end"]]
    hunks, pos = [], 0
    for g in groups:
        for i in range(pos, g["start"]):
            hunks.append({"kind": "same", "base": [base[i]], "mine": [base[i]], "theirs": [base[i]]})
        sides = {e[3] for e in g["edits"]}
        m, t, b = build(g, "m"), build(g, "t"), base[g["start"]:g["end"]]
        kind = "theirs" if sides == {"t"} else "mine" if sides == {"m"} or m == t else "conflict"
        hunks.append({"kind": kind, "base": b, "mine": m, "theirs": t})
        pos = g["end"]
    for i in range(pos, len(base)):
        hunks.append({"kind": "same", "base": [base[i]], "mine": [base[i]], "theirs": [base[i]]})
    return hunks


def resolve(hunks, choices=None):
    out = []
    for i, h in enumerate(hunks):
        pick = (choices or {}).get(i) or h.get("choice")
        out += h["mine"] if h["kind"] == "mine" or (h["kind"] == "conflict" and pick == "mine") else h["theirs"]
    return out


class People:
    def __init__(self, path):
        self.path = str(path)
        with self._c() as c:
            c.executescript(SCHEMA)

    def _c(self):
        c = sqlite3.connect(self.path, timeout=10)
        c.row_factory = sqlite3.Row
        return c

    def _person(self, r):
        return {"id": r["id"], "name": r["name"], "country": r["country"], "source": r["source"],
                "base": json.loads(r["base"]), "approved": json.loads(r["approved"]), "last_mailed": r["last_mailed"]}

    # -- recognising -----------------------------------------------------------------------
    def match(self, name, country, source, lines):
        """lines = cleaner output for the new text. -> {status: new|same|changed|possible, person?, merged?, hunks?}"""
        key, country = name_key(name), (country or "").upper()
        pc, hn = addr_keys(lines)
        with self._c() as c:
            ids = {r[0] for r in c.execute("SELECT id FROM people WHERE key=?", (key,))}
            ids |= {r[0] for r in c.execute("SELECT person_id FROM aliases WHERE key=?", (key,))}
            cands = [self._person(r) for r in c.execute(f"SELECT * FROM people WHERE id IN ({','.join('?' * len(ids)) or 'NULL'})", tuple(ids))
                     if not country or not r["country"] or r["country"] == country] if ids else []
            if cands:
                def score(p):
                    ppc, phn = addr_keys(p["approved"])
                    return (norm_source(p["source"]) == norm_source(source), ppc == pc and phn == hn, p["last_mailed"] or 0)
                p = max(cands, key=score)
                if norm_source(p["source"]) == norm_source(source):
                    return {"status": "same", "person": p, "merged": p["approved"]}
                hunks = three_way(p["base"], p["approved"], lines)
                for h in hunks:
                    if h["kind"] == "conflict":
                        h["choice"] = "theirs"
                return {"status": "changed", "person": p, "hunks": hunks, "merged": resolve(hunks)}
            if pc and hn:                                    # loose: similar name, same postcode and house number
                best = None
                for r in c.execute("SELECT * FROM people WHERE pc=? AND hn=?", (pc, hn)):
                    sc = fuzz.token_sort_ratio(key, r["key"])
                    if sc >= FUZZY_MIN and (not country or not r["country"] or r["country"] == country) and (best is None or sc > best[0]):
                        best = (sc, r)
                if best:
                    return {"status": "possible", "person": self._person(best[1]), "score": round(best[0])}
        return {"status": "new"}

    def confirm(self, name, person_id):
        with self._c() as c:
            c.execute("INSERT OR REPLACE INTO aliases(key, person_id) VALUES (?,?)", (name_key(name), int(person_id)))

    # -- remembering ----------------------------------------------------------------------------
    def remember(self, name, country, source, base, approved):
        key, country = name_key(name), (country or "").upper()
        pc, hn = addr_keys(approved)
        now = time.time()
        with self._c() as c:
            row = c.execute("SELECT id FROM people WHERE key=? AND (country=? OR country='' OR country IS NULL)", (key, country)).fetchone()
            if not row:
                row = c.execute("SELECT person_id FROM aliases WHERE key=?", (key,)).fetchone()
            vals = (key, name, country, source or "", json.dumps(base or approved), json.dumps(approved), pc, hn, now, now)
            if row:
                c.execute("UPDATE people SET key=?, name=?, country=?, source=?, base=?, approved=?, pc=?, hn=?, last_mailed=?, updated=? WHERE id=?", (*vals, row[0]))
            else:
                c.execute("INSERT INTO people(key, name, country, source, base, approved, pc, hn, last_mailed, updated) VALUES (?,?,?,?,?,?,?,?,?,?)", vals)

    # -- management -------------------------------------------------------------------------------
    def all(self):
        with self._c() as c:
            return [self._person(r) for r in c.execute("SELECT * FROM people ORDER BY name COLLATE NOCASE")]

    def delete(self, pid):
        with self._c() as c:
            c.execute("DELETE FROM people WHERE id=?", (pid,))
            c.execute("DELETE FROM aliases WHERE person_id=?", (pid,))

    def export_csv(self):
        buf = io.StringIO(); w = csv.writer(buf)
        w.writerow(["name", "country", "last_mailed", "source"] + [f"a{i}" for i in range(1, 8)])
        for p in self.all():
            lines = (p["approved"] + [""] * 7)[:7]
            w.writerow([p["name"], p["country"], time.strftime("%Y-%m-%d", time.localtime(p["last_mailed"] or 0)), p["source"], *lines])
        return buf.getvalue()
