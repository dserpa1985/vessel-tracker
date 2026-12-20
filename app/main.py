"""FastAPI application: REST + WebSocket push + dashboard."""
from __future__ import annotations

import asyncio
import contextlib
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .config import Settings
from .db import Database
from .models import TelemetryIn, TelemetryOut
from .service import TelemetryService
from .ws import ConnectionManager

STATIC_DIR = Path(__file__).parent / "static"
log = logging.getLogger("vessel_tracker")


def create_app(settings: Optional[Settings] = None) -> FastAPI:
    settings = settings or Settings.from_env()
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO").upper(),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db = Database(settings.db_path, settings.spatialite_path)
        manager = ConnectionManager()
        service = TelemetryService(db, manager, settings.speed_alert_knots, settings.heading_change_alert_deg)
        app.state.db, app.state.ws, app.state.service = db, manager, service
        app.state.feed = None
        task = None
        source = settings.effective_source()
        if settings.data_source == "aisstream" and not settings.aisstream_api_key:
            log.warning("DATA_SOURCE=aisstream but AISSTREAM_API_KEY is not set; no live feed started")
        elif settings.data_source not in ("simulator", "aisstream", "none"):
            log.warning("Unknown DATA_SOURCE=%r; no feed started", settings.data_source)
        if source == "simulator":
            from .simulator import Simulator
            app.state.feed = Simulator(service, interval=settings.sim_interval_seconds)
        elif source == "aisstream":
            from .aisstream import AISStreamClient
            app.state.feed = AISStreamClient(service, settings.aisstream_api_key, settings.ais_bbox,
                                             settings.aisstream_url, settings.aisstream_proxy)
        if app.state.feed is not None:
            task = asyncio.create_task(app.state.feed.run())
        try:
            yield
        finally:
            if app.state.feed is not None:
                app.state.feed.stop()
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
            db.close()

    app = FastAPI(title="Vessel Tracking & Anomaly Detection", version="0.2.0", lifespan=lifespan)
    app.state.settings = settings
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/", include_in_schema=False)
    async def dashboard():
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/health")
    async def health():
        feed = app.state.feed
        info = {
            "status": "ok" if app.state.db.ping() else "degraded",
            "data_source": settings.effective_source(),
            "data_source_requested": settings.data_source,
            "aisstream_key_configured": bool(settings.aisstream_api_key),
            "spatialite_loaded": app.state.db.spatialite_loaded,
            "ai_advisory": "not implemented",
            "websocket_clients": app.state.ws.count,
            "counts": app.state.db.counts(),
            "rules": {"speed_alert_knots_gt": settings.speed_alert_knots,
                      "heading_change_alert_deg_gt": settings.heading_change_alert_deg},
        }
        if feed is not None and hasattr(feed, "status"):
            info["aisstream"] = feed.status()
        return info

    @app.post("/api/telemetry", response_model=TelemetryOut, status_code=201)
    async def post_telemetry(t: TelemetryIn):
        return await app.state.service.ingest(t)

    @app.get("/api/vessels", response_model=list[TelemetryOut])
    async def vessels():
        return app.state.db.latest_positions()

    @app.get("/api/telemetry", response_model=list[TelemetryOut])
    async def telemetry(limit: int = Query(100, ge=1, le=1000), vessel_id: Optional[str] = None):
        return app.state.db.recent_telemetry(limit, vessel_id)

    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket):
        await app.state.ws.connect(ws)
        try:
            while True:
                await ws.receive_text()  # keepalive / ignore client messages
        except WebSocketDisconnect:
            pass
        finally:
            await app.state.ws.disconnect(ws)

    return app


app = create_app()
