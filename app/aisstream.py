"""Live AIS adapter for aisstream.io (server-side WebSocket client).

Docs: https://aisstream.io/documentation
* Connects to wss://stream.aisstream.io/v0/stream with permessage-deflate.
* Sends the subscription message immediately after connect (provider requires < 3 s).
* Frames arrive as binary UTF-8 JSON.
* PositionReport / StandardClassBPositionReport -> normalize_provider_position -> TelemetryService.
* ShipStaticData -> stores the vessel name only.
The API key is read from the environment and is never logged or included in exceptions we raise.
"""
from __future__ import annotations

import asyncio
import json
import logging
import random
from datetime import datetime, timezone
from typing import Any, Optional

from .ais import AISNormalizationError, normalize_provider_position, valid_mmsi
from .models import TelemetryIn

log = logging.getLogger(__name__)

POSITION_TYPES = ("PositionReport", "StandardClassBPositionReport")
STATIC_TYPE = "ShipStaticData"
FILTER_TYPES = ["PositionReport", "StandardClassBPositionReport", "ShipStaticData"]


def build_subscription(api_key: str, bbox: list) -> dict[str, Any]:
    return {"APIKey": api_key, "BoundingBoxes": bbox, "FilterMessageTypes": list(FILTER_TYPES)}


def parse_time_utc(raw: Any) -> Optional[datetime]:
    """Parse MetaData.time_utc, e.g. '2026-11-13 12:34:56.123456789 +0000 UTC'."""
    if not isinstance(raw, str) or not raw.strip():
        return None
    s = raw.strip().replace(" UTC", "").strip()
    parts = s.split(" ")
    try:
        date_part, time_part = parts[0], parts[1]
        if "." in time_part:
            base, frac = time_part.split(".", 1)
            time_part = f"{base}.{frac[:6]}"
        dt = datetime.fromisoformat(f"{date_part}T{time_part}")
        return dt.replace(tzinfo=timezone.utc)
    except (IndexError, ValueError):
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            return None


def _clean_name(v: Any) -> Optional[str]:
    if not isinstance(v, str):
        return None
    v = v.replace("@", " ").strip()
    return v or None


def decode_frame(frame: bytes | str) -> dict[str, Any]:
    if isinstance(frame, (bytes, bytearray)):
        frame = bytes(frame).decode("utf-8")
    return json.loads(frame)


def map_message(msg: dict[str, Any]) -> Optional[tuple[str, Any]]:
    """Map one decoded aisstream message.

    Returns ("position", TelemetryIn), ("static", (vessel_id, name)), ("error", text) or None (ignored).
    """
    if not isinstance(msg, dict):
        return None
    if "error" in msg and "MessageType" not in msg:
        return ("error", str(msg.get("error")))
    mtype = msg.get("MessageType")
    meta = msg.get("MetaData") or {}
    body = (msg.get("Message") or {}).get(mtype) or {}
    mmsi = meta.get("MMSI", body.get("UserID"))

    if mtype in POSITION_TYPES:
        if body.get("Valid") is False:
            return None
        try:
            t = normalize_provider_position(
                mmsi=mmsi,
                latitude=body.get("Latitude", meta.get("latitude")),
                longitude=body.get("Longitude", meta.get("longitude")),
                sog=body.get("Sog"),
                cog=body.get("Cog"),
                true_heading=body.get("TrueHeading"),
                timestamp=parse_time_utc(meta.get("time_utc")),
                name=_clean_name(meta.get("ShipName")),
                source="ais",
            )
        except (AISNormalizationError, ValueError):
            return None
        return ("position", t)

    if mtype == STATIC_TYPE:
        m = valid_mmsi(mmsi)
        name = _clean_name(body.get("Name")) or _clean_name(meta.get("ShipName"))
        if m is None or name is None:
            return None
        return ("static", (f"AIS-{m}", name))
    return None


def backoff_delay(attempt: int, base: float = 1.0, cap: float = 60.0, rng: random.Random | None = None) -> float:
    """Exponential backoff with full jitter: uniform(0, min(cap, base * 2**attempt))."""
    r = rng or random
    return r.uniform(0, min(cap, base * (2 ** max(0, attempt))))


class AISStreamClient:
    def __init__(self, service, api_key: str, bbox: list,
                 url: str = "wss://stream.aisstream.io/v0/stream", proxy: str = "auto"):
        self.service = service
        self._api_key = api_key  # never logged
        self.bbox = bbox
        self.url = url
        # websockets >= 15: proxy=True reads HTTPS_PROXY from env; None disables; str = explicit URL
        self._proxy = True if proxy == "auto" else (None if proxy.lower() == "none" else proxy)
        self.connected = False
        self.messages_received = 0
        self.positions_ingested = 0
        self.last_message_at: Optional[str] = None
        self.last_error: Optional[str] = None
        self._stop = asyncio.Event()

    def status(self) -> dict[str, Any]:
        return {
            "connected": self.connected,
            "messages_received": self.messages_received,
            "positions_ingested": self.positions_ingested,
            "last_message_at": self.last_message_at,
            "last_error": self.last_error,
            "bounding_boxes": self.bbox,
        }

    def stop(self) -> None:
        self._stop.set()

    def _safe(self, text: str) -> str:
        return text.replace(self._api_key, "***") if self._api_key else text

    def _proxy_kwargs(self) -> dict[str, Any]:
        import inspect
        from websockets.asyncio.client import connect
        if "proxy" in inspect.signature(connect.__init__).parameters:
            return {"proxy": self._proxy}
        return {}  # older websockets without proxy support

    async def handle_frame(self, frame: bytes | str) -> None:
        try:
            msg = decode_frame(frame)
        except (UnicodeDecodeError, json.JSONDecodeError):
            log.debug("aisstream: undecodable frame skipped")
            return
        self.messages_received += 1
        self.last_message_at = datetime.now(timezone.utc).isoformat()
        mapped = map_message(msg)
        if mapped is None:
            return
        kind, payload = mapped
        if kind == "position":
            await self.service.ingest(payload)
            self.positions_ingested += 1
        elif kind == "static":
            vessel_id, name = payload
            await self.service.update_vessel_name(vessel_id, name, "ais")
        elif kind == "error":
            self.last_error = self._safe(payload)
            log.error("aisstream error message: %s", self.last_error)

    async def run(self) -> None:
        from websockets.asyncio.client import connect  # websockets >= 13

        attempt = 0
        while not self._stop.is_set():
            try:
                async with connect(self.url, compression="deflate", open_timeout=10,
                                   ping_interval=20, ping_timeout=20, max_size=2 ** 22,
                                   **self._proxy_kwargs()) as ws:
                    # Must be sent within 3 seconds of connecting.
                    await asyncio.wait_for(
                        ws.send(json.dumps(build_subscription(self._api_key, self.bbox))), timeout=2.5)
                    self.connected = True
                    self.last_error = None
                    log.info("aisstream socket open; subscription sent for %d bounding box(es)", len(self.bbox))
                    got_data = False
                    async for frame in ws:
                        if not got_data:
                            got_data = True
                            attempt = 0  # reset backoff once the stream actually delivers
                        await self.handle_frame(frame)
                        if self._stop.is_set():
                            break
            except asyncio.CancelledError:
                self.connected = False
                raise
            except Exception as exc:  # network errors, closed connection, auth rejection
                self.last_error = self._safe(f"{type(exc).__name__}: {exc}")
                log.warning("aisstream connection error: %s", self.last_error)
            finally:
                self.connected = False
            if self._stop.is_set():
                break
            delay = backoff_delay(attempt)
            attempt = min(attempt + 1, 10)
            log.info("aisstream reconnecting in %.1fs", delay)
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=delay)
            except asyncio.TimeoutError:
                pass
