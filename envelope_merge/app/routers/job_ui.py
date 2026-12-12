"""The jobs page (/jobs) and what only it needs: its script files, and the remembered people with their address lines."""
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from core.people import People


def make_router(people: People) -> APIRouter:
    router = APIRouter()
    static = Path(__file__).resolve().parent.parent / "static"
    assets = {"jobs.js": "text/javascript", "scanner.js": "text/javascript"}

    @router.get("/jobs")
    def jobs_page():
        return FileResponse(static / "jobs.html")

    @router.get("/ui/{name}")
    def asset(name: str):
        if name not in assets:
            raise HTTPException(404)
        return FileResponse(static / name, media_type=assets[name])

    @router.get("/api/people/saved")
    def saved():
        """Everyone remembered, with the address lines last approved, ready to become recipients."""
        return [{"id": p["id"], "name": p["name"], "country": p["country"], "lines": p["approved"], "base": p["base"],
                 "source": p["source"], "last_mailed": p["last_mailed"]} for p in people.all()]

    return router
