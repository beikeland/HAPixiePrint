"""The app shell's script files, the remembered people with their address lines, and the old /jobs address (now the envelopes task)."""
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse

from core.people import People


def make_router(people: People) -> APIRouter:
    router = APIRouter()
    static = Path(__file__).resolve().parent.parent / "static"
    assets = {"shell.js": "text/javascript", "setup.js": "text/javascript", "scanner.js": "text/javascript"}

    @router.get("/jobs")
    def jobs_page(request: Request):
        return RedirectResponse("./?task=envelopes" + ("&" + request.url.query if request.url.query else ""))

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
