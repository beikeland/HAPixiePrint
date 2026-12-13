"""Print tasks. A task is a folder in here: __init__.py with TASK = {"id", "name", "order"} (and, if it has an API of its own,
make_router(ctx) -> APIRouter), plus ui.js, the panel the shell mounts (and optionally ui.css). The shell lists the tasks from
/api/tasks and loads every ui.js, so a new task touches nothing outside its own folder.

ctx is what the server shares with tasks: jobs, ledger, people, profiles, printers, templates (a Path), data (a Path)."""
import importlib
import pkgutil
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

HERE = Path(__file__).resolve().parent
FILES = {"ui.js": "text/javascript", "ui.css": "text/css"}


def discover():
    """-> [(TASK dict, module)] ordered by TASK['order'] then name."""
    found = []
    for m in pkgutil.iter_modules([str(HERE)]):
        if m.ispkg:
            mod = importlib.import_module(f"{__name__}.{m.name}")
            if getattr(mod, "TASK", None):
                found.append((mod.TASK, mod))
    return sorted(found, key=lambda x: (x[0].get("order", 100), x[0]["name"]))


def load(app, ctx):
    found = discover()
    folders = {t["id"]: Path(mod.__file__).resolve().parent for t, mod in found}
    router = APIRouter()

    @router.get("/api/tasks")
    def tasks():
        return [{"id": t["id"], "name": t["name"], "ui": f"tasks/{t['id']}/ui.js",
                 "css": f"tasks/{t['id']}/ui.css" if (folders[t["id"]] / "ui.css").is_file() else None} for t, _ in found]

    @router.get("/tasks/{task_id}/{name}")
    def asset(task_id: str, name: str):
        path = folders[task_id] / name if task_id in folders and name in FILES else None
        if not path or not path.is_file():
            raise HTTPException(404)
        return FileResponse(path, media_type=FILES[name])

    app.include_router(router)
    for _, mod in found:
        if hasattr(mod, "make_router"):
            app.include_router(mod.make_router(ctx))
