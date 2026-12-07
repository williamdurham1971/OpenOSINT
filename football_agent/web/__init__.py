"""Served lazy-loading web app. ``mount(app)`` adds /api/v2 (if missing) and serves /app."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, RedirectResponse

INDEX = Path(__file__).parent / "index.html"


def mount(app: FastAPI, include_api: bool = True) -> None:
    if include_api and not any(
        getattr(r, "path", "").startswith("/api/v2/") for r in app.router.routes
    ):
        from ..api_v2 import router

        app.include_router(router)

    @app.get("/app", response_class=HTMLResponse, include_in_schema=False)
    def web_app() -> HTMLResponse:
        return HTMLResponse(INDEX.read_text(encoding="utf-8"))

    @app.get("/app/", include_in_schema=False)
    def web_app_slash() -> RedirectResponse:
        return RedirectResponse("/app")
