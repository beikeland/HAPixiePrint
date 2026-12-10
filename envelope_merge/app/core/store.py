"""Small JSON-file stores (printers, profiles) in the app's config folder, so they can be edited or backed up by hand."""
import json
import re
import uuid
from pathlib import Path


def safe_name(name):
    n = re.sub(r"[^\w .-]", "", (name or "").strip()).strip(" .")
    n = re.sub(r"\.svg$", "", n, flags=re.I).strip()
    if not n:
        raise ValueError("Give it a name (letters, digits, spaces, - and _)")
    return n[:60]


class JsonList:
    def __init__(self, path):
        self.path = Path(path)

    def all(self):
        try:
            return json.loads(self.path.read_text())
        except (FileNotFoundError, ValueError):
            return []

    def _save(self, items):
        self.path.write_text(json.dumps(items, indent=1, ensure_ascii=False))

    def get(self, id_):
        return next((i for i in self.all() if i["id"] == id_), None)

    def upsert(self, item):
        items = self.all()
        if not item.get("id"):
            item = {**item, "id": uuid.uuid4().hex[:8]}
        items = [item if i["id"] == item["id"] else i for i in items] if any(i["id"] == item["id"] for i in items) else items + [item]
        self._save(items)
        return item

    def delete(self, id_):
        self._save([i for i in self.all() if i["id"] != id_])
