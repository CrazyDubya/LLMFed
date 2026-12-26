"""Serve the built web app from the API, so one process runs the whole game.

``npm run build`` in ``web-ui/`` leaves the pages in ``web-ui/dist``. When that
folder exists the server hands them out next to the API: files by name, and
``index.html`` for any other page a browser opens, since the web app does its
own routing (``/play``, ``/join/ABC123``). Without the folder nothing changes.
"""

import os
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Request
from starlette.responses import FileResponse, Response
from starlette.types import ASGIApp, Receive, Scope, Send

_DEFAULT_DIR = Path(__file__).resolve().parent.parent / "web-ui" / "dist"


def web_dir() -> Optional[Path]:
    """Where the built web app is, or None when it hasn't been built."""
    folder = Path(os.getenv("LLMFED_WEB_DIR") or _DEFAULT_DIR).resolve()
    return folder if (folder / "index.html").is_file() else None


def _page_policy(request: Request) -> str:
    """The API's own policy is stricter; the pages also need inline styles, drawn images and the live feed.

    Older Safari doesn't count a WebSocket to the same host as 'self', so the host is named too.
    """
    host = request.url.netloc
    return (
        "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
        f"font-src 'self' data:; connect-src 'self' ws://{host} wss://{host}; "
        "object-src 'none'; base-uri 'self'; frame-ancestors 'none'"
    )


def wants_page(request: Request) -> bool:
    """A browser opening an address asks for HTML; API clients don't."""
    return request.method in ("GET", "HEAD") and "text/html" in request.headers.get("accept", "")


def web_page(request: Request) -> Optional[Response]:
    """The web app's start page, or None when there is no build to serve."""
    folder = web_dir()
    if folder is None:
        return None
    # Always ask again for the start page: it names the current build's files.
    return FileResponse(folder / "index.html", headers={
        "Cache-Control": "no-cache", "Content-Security-Policy": _page_policy(request),
    })


def _web_file(path: str) -> Optional[Response]:
    folder = web_dir()
    if folder is None:
        return None
    target = (folder / path.lstrip("/")).resolve()
    if not target.is_relative_to(folder) or not target.is_file():
        return None
    # Vite puts a hash of the contents in every name under assets/, so those never change.
    kept = target.parent.name == "assets"
    return FileResponse(target, headers={
        "Cache-Control": "public, max-age=31536000, immutable" if kept else "public, max-age=3600",
    })


def serve_web_app(app: FastAPI) -> None:
    """Answer what no API route matches with the web app, and leave the rest a 404."""
    not_found: ASGIApp = app.router.default

    async def web_or_not_found(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] in ("GET", "HEAD"):
            request = Request(scope)
            response = _web_file(request.url.path) or (web_page(request) if wants_page(request) else None)
            if response is not None:
                await response(scope, receive, send)
                return
        await not_found(scope, receive, send)

    app.router.default = web_or_not_found
