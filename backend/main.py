"""FastAPI application assembly."""
from __future__ import annotations

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from backend.config import DIST_DIR
from backend.routers import maps, cameras, drones, formats, image_missions, jobs, live, mission_agent, missions, planner, task4
from backend.services.images import _autoload_image_missions
from backend.services.telemetry import _load_default
from backend.services.offline_persistence import restore_snapshot, save_snapshot

app = FastAPI(title="Drone Oversight Dashboard", version="1.0")

if (DIST_DIR / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=DIST_DIR / "assets"), name="assets")

for _module in (missions, formats, cameras, planner, drones, image_missions, task4, jobs, live, maps, mission_agent):
    app.include_router(_module.router)

restore_snapshot()
_load_default()
_autoload_image_missions()


@app.middleware("http")
async def persist_offline_uploads(request, call_next):
    """Persist uploaded missions after successful local API requests."""
    import logging
    response = await call_next(request)
    path = request.url.path
    if response.status_code < 400 and (
        (request.method == "POST" and path == "/upload")
        or (request.method == "DELETE" and path.startswith("/upload/"))
        or (request.method == "POST" and path in ("/image_missions/upload", "/image_missions/load"))
    ):
        try:
            save_snapshot()
        except Exception:
            logging.getLogger(__name__).exception("Could not persist offline upload")
    return response


@app.get("/", response_class=HTMLResponse)
async def serve_dashboard():
    html_path = DIST_DIR / "index.html"
    if not html_path.exists():
        raise HTTPException(status_code=404, detail="Dashboard not built yet. Please run 'npm run build'.")
    headers = {"Referrer-Policy": "strict-origin-when-cross-origin"}
    if maps.offline_only():
        # Defense in depth: block remote basemap images even if the client is stale.
        headers["Content-Security-Policy"] = "img-src 'self' data: blob:"
    return HTMLResponse(html_path.read_text(encoding="utf-8"), headers=headers)
# DRONEANALYTICS_OFFLINE_INTEGRATION_20261212
