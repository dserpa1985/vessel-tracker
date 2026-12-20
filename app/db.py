"""SQLite persistence with constraints and indexes (single-process use)."""
from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
from typing import Any

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS vessels (
    vessel_id   TEXT PRIMARY KEY CHECK (length(vessel_id) BETWEEN 1 AND 64),
    name        TEXT,
    source      TEXT,
    first_seen  TEXT NOT NULL,
    last_seen   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS telemetry (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    vessel_id    TEXT NOT NULL REFERENCES vessels(vessel_id),
    ts           TEXT NOT NULL,
    received_at  TEXT NOT NULL,
    latitude     REAL NOT NULL CHECK (latitude BETWEEN -90 AND 90),
    longitude    REAL NOT NULL CHECK (longitude BETWEEN -180 AND 180),
    speed_knots  REAL CHECK (speed_knots IS NULL OR speed_knots >= 0),
    heading_deg  REAL CHECK (heading_deg IS NULL OR (heading_deg >= 0 AND heading_deg < 360)),
    source       TEXT NOT NULL,
    status       TEXT NOT NULL CHECK (status IN ('OK', 'ALERT')),
    reasons      TEXT NOT NULL DEFAULT '[]'
);

CREATE INDEX IF NOT EXISTS idx_telemetry_vessel_id ON telemetry(vessel_id, id);
CREATE INDEX IF NOT EXISTS idx_telemetry_vessel_ts ON telemetry(vessel_id, ts);
CREATE INDEX IF NOT EXISTS idx_telemetry_ts ON telemetry(ts);
CREATE INDEX IF NOT EXISTS idx_telemetry_status ON telemetry(status);
"""


class Database:
    def __init__(self, path: str, spatialite_path: str | None = None):
        self.path = path
        if path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        if path != ":memory:":
            self.conn.execute("PRAGMA journal_mode = WAL")
        self.spatialite_loaded = self._try_spatialite(spatialite_path)
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def _try_spatialite(self, path: str | None) -> bool:
        """Best effort only. No geometry columns or spatial indexes are created."""
        candidates = [path] if path else ["mod_spatialite"]
        try:
            self.conn.enable_load_extension(True)
        except (AttributeError, sqlite3.Error):
            return False
        try:
            for c in candidates:
                try:
                    self.conn.load_extension(c)
                    log.info("SpatiaLite extension loaded")
                    return True
                except sqlite3.Error:
                    continue
            return False
        finally:
            try:
                self.conn.enable_load_extension(False)
            except sqlite3.Error:
                pass

    def close(self) -> None:
        with self._lock:
            self.conn.close()

    def ping(self) -> bool:
        with self._lock:
            return self.conn.execute("SELECT 1").fetchone()[0] == 1

    # --- vessels -----------------------------------------------------------
    def upsert_vessel(self, vessel_id: str, name: str | None, source: str | None, seen: str) -> None:
        with self._lock:
            self.conn.execute(
                """INSERT INTO vessels(vessel_id, name, source, first_seen, last_seen)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(vessel_id) DO UPDATE SET
                     name = COALESCE(excluded.name, vessels.name),
                     source = COALESCE(excluded.source, vessels.source),
                     last_seen = MAX(vessels.last_seen, excluded.last_seen)""",
                (vessel_id, name, source, seen, seen),
            )
            self.conn.commit()

    def previous_point(self, vessel_id: str) -> sqlite3.Row | None:
        with self._lock:
            return self.conn.execute(
                "SELECT * FROM telemetry WHERE vessel_id = ? ORDER BY id DESC LIMIT 1", (vessel_id,)
            ).fetchone()

    def insert_telemetry(self, row: dict[str, Any]) -> int:
        with self._lock:
            cur = self.conn.execute(
                """INSERT INTO telemetry(vessel_id, ts, received_at, latitude, longitude, speed_knots,
                                         heading_deg, source, status, reasons)
                   VALUES (:vessel_id, :ts, :received_at, :latitude, :longitude, :speed_knots,
                           :heading_deg, :source, :status, :reasons)""",
                {**row, "reasons": json.dumps(row["reasons"])},
            )
            self.conn.commit()
            return int(cur.lastrowid)

    def latest_positions(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self.conn.execute(
                """SELECT t.*, v.name AS name
                   FROM telemetry t
                   JOIN (SELECT vessel_id, MAX(id) AS max_id FROM telemetry GROUP BY vessel_id) m
                     ON t.id = m.max_id
                   JOIN vessels v ON v.vessel_id = t.vessel_id
                   ORDER BY t.vessel_id"""
            ).fetchall()
        return [row_to_dict(r) for r in rows]

    def recent_telemetry(self, limit: int, vessel_id: str | None = None) -> list[dict[str, Any]]:
        sql = """SELECT t.*, v.name AS name FROM telemetry t JOIN vessels v ON v.vessel_id = t.vessel_id"""
        params: tuple = ()
        if vessel_id:
            sql += " WHERE t.vessel_id = ?"
            params = (vessel_id,)
        sql += " ORDER BY t.id DESC LIMIT ?"
        with self._lock:
            rows = self.conn.execute(sql, params + (limit,)).fetchall()
        return [row_to_dict(r) for r in rows]

    def counts(self) -> dict[str, int]:
        with self._lock:
            v = self.conn.execute("SELECT COUNT(*) FROM vessels").fetchone()[0]
            t = self.conn.execute("SELECT COUNT(*) FROM telemetry").fetchone()[0]
        return {"vessels": v, "telemetry": t}


def row_to_dict(r: sqlite3.Row) -> dict[str, Any]:
    d = dict(r)
    d["reasons"] = json.loads(d.get("reasons") or "[]")
    d["timestamp"] = d.pop("ts")
    return d
