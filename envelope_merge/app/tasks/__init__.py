"""Print tasks. A task is a folder in here: __init__.py with TASK = {"id", "name", "order", "scripts"} (and, if it has an API of
its own, make_router(ctx) -> APIRouter), plus the scripts it lists (default ["ui.js"]; the shell loads them in that order and
the last one registers the task) and optionally ui.css. The shell lists the tasks from /api/tasks, so a new task touches
nothing outside its own folder.

ctx is what the server shares with tasks: jobs, ledger, people, profiles, printers, templates (a Path), data (a Path)."""
import importlib
import pkgutil
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

HERE = Path(__file__).resolve().parent


def scripts_of(task):
    return task.get("scripts", ["ui.js"])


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
        return [{"id": t["id"], "name": t["name"], "scripts": [f"tasks/{t['id']}/{n}" for n in scripts_of(t)],
                 "css": f"tasks/{t['id']}/ui.css" if (folders[t["id"]] / "ui.css").is_file() else None} for t, _ in found]

    @router.get("/tasks/{task_id}/{name}")
    def asset(task_id: str, name: str):
        task = next((t for t, _ in found if t["id"] == task_id), None)
        path = folders[task_id] / name if task and (name in scripts_of(task) or name == "ui.css") else None
        if not path or not path.is_file():
            raise HTTPException(404)
        return FileResponse(path, media_type="text/css" if name.endswith(".css") else "text/javascript")

    app.include_router(router)
    for _, mod in found:
        if hasattr(mod, "make_router"):
            app.include_router(mod.make_router(ctx))
