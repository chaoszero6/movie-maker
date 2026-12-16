"""The public review page: the only part of the dashboard that the internet can reach.

`site` is a separate little app with three read-only routes: the page, the list, and the files of items on that list.
The dashboard shows it at /share/, and also serves it alone on port 8621. The owner's tunnel points at 8621, never at 8620,
so the dashboard's own pages and API are never behind the public address. Taking an item off the list stops it at once."""
from __future__ import annotations

import threading

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse

from moviemaker import config, share

PORT = 8621
PAGE = config.ROOT / "server" / "share_page.html"
site = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
_HEADERS = {"X-Robots-Tag": "noindex", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"}


@site.get("/")
def page():
    return FileResponse(PAGE, media_type="text/html", headers={**_HEADERS, "Cache-Control": "no-cache"})


@site.get("/items.json")
def listing():
    return JSONResponse(share.items(), headers={**_HEADERS, "Cache-Control": "no-store"})


@site.get("/media/{name}")
def media(name: str):
    rel = f"media/{name}"
    if rel not in share.files():
        raise HTTPException(404)
    f = share.folder() / rel
    if not f.is_file():
        raise HTTPException(404)
    return FileResponse(f, headers={**_HEADERS, "Cache-Control": "public, max-age=3600"})


def serve(background: bool = True) -> None:
    import uvicorn
    srv = uvicorn.Server(uvicorn.Config(site, host="0.0.0.0", port=PORT, log_level="warning"))
    srv.run() if not background else threading.Thread(target=srv.run, daemon=True, name="share-site").start()


if __name__ == "__main__":
    serve(background=False)
