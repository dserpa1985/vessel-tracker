"""Single ingestion path used by REST, the simulator, and the AIS adapter."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .db import Database
from .models import TelemetryIn
from .rules import evaluate
from .ws import ConnectionManager


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class TelemetryService:
    def __init__(self, db: Database, ws: ConnectionManager, speed_limit: float, heading_limit: float):
        self.db = db
        self.ws = ws
        self.speed_limit = speed_limit
        self.heading_limit = heading_limit

    def store(self, t: TelemetryIn) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        ts = _iso(t.timestamp or now)
        received = _iso(now)
        prev = self.db.previous_point(t.vessel_id)
        prev_heading = prev["heading_deg"] if prev is not None else None
        result = evaluate(t.speed_knots, t.heading_deg, prev_heading, self.speed_limit, self.heading_limit)
        self.db.upsert_vessel(t.vessel_id, t.name, t.source, received)
        row = {
            "vessel_id": t.vessel_id,
            "ts": ts,
            "received_at": received,
            "latitude": t.latitude,
            "longitude": t.longitude,
            "speed_knots": t.speed_knots,
            "heading_deg": t.heading_deg,
            "source": t.source,
            "status": result.status,
            "reasons": result.reasons,
        }
        row_id = self.db.insert_telemetry(row)
        out = dict(row)
        out["timestamp"] = out.pop("ts")
        out["id"] = row_id
        out["name"] = t.name if t.name else self._name_of(t.vessel_id)
        return out

    def _name_of(self, vessel_id: str) -> str | None:
        with self.db._lock:
            r = self.db.conn.execute("SELECT name FROM vessels WHERE vessel_id = ?", (vessel_id,)).fetchone()
        return r["name"] if r else None

    async def ingest(self, t: TelemetryIn) -> dict[str, Any]:
        record = self.store(t)
        await self.ws.broadcast({"type": "telemetry", "data": record})
        return record

    async def update_vessel_name(self, vessel_id: str, name: str | None, source: str) -> None:
        """Static data (no position): remember the name and tell dashboards."""
        if not name:
            return
        self.db.upsert_vessel(vessel_id, name, source, _iso(datetime.now(timezone.utc)))
        await self.ws.broadcast({"type": "vessel", "data": {"vessel_id": vessel_id, "name": name}})
