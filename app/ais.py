"""AIS normalization boundary.

Accepts *already decoded* provider fields (not raw NMEA) and returns a validated TelemetryIn.
AIS "not available" sentinels are converted to None:
  latitude 91, longitude 181, SOG 102.3 (102.2 means >=102.2 kn), COG 360, true heading 511.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Optional

from .models import TelemetryIn

LAT_UNAVAILABLE = 91.0
LON_UNAVAILABLE = 181.0
SOG_UNAVAILABLE = 102.3
COG_UNAVAILABLE = 360.0
HEADING_UNAVAILABLE = 511


class AISNormalizationError(ValueError):
    """Raised when a provider record cannot be turned into a usable position."""


def _num(v: Any) -> Optional[float]:
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def valid_mmsi(mmsi: Any) -> Optional[str]:
    try:
        n = int(mmsi)
    except (TypeError, ValueError):
        return None
    if 1 <= n <= 999_999_999:
        return f"{n:09d}" if n >= 100_000_000 else str(n)
    return None


def normalize_provider_position(
    *,
    mmsi: Any = None,
    vessel_id: Optional[str] = None,
    latitude: Any,
    longitude: Any,
    sog: Any = None,
    cog: Any = None,
    true_heading: Any = None,
    timestamp: Optional[datetime] = None,
    name: Optional[str] = None,
    source: str = "ais",
) -> TelemetryIn:
    """Normalize decoded AIS-style fields into a TelemetryIn.

    * vessel_id defaults to "AIS-<mmsi>".
    * heading_deg = true_heading when available (0..359), otherwise COG when available, else None.
    * speed_knots = SOG when available, else None.
    Raises AISNormalizationError if there is no usable identity or position.
    """
    if vessel_id is None:
        m = valid_mmsi(mmsi)
        if m is None:
            raise AISNormalizationError("missing or invalid MMSI")
        vessel_id = f"AIS-{m}"

    lat, lon = _num(latitude), _num(longitude)
    if lat is None or lon is None:
        raise AISNormalizationError("missing position")
    if lat == LAT_UNAVAILABLE or lon == LON_UNAVAILABLE or not (-90 <= lat <= 90) or not (-180 <= lon <= 180):
        raise AISNormalizationError("position unavailable or out of range")
    if lat == 0.0 and lon == 0.0:
        raise AISNormalizationError("null-island position (0,0) rejected")

    speed = _num(sog)
    if speed is not None and (speed < 0 or speed >= SOG_UNAVAILABLE):
        speed = None

    heading: Optional[float] = None
    th = _num(true_heading)
    if th is not None and th != HEADING_UNAVAILABLE and 0 <= th < 360:
        heading = th
    else:
        c = _num(cog)
        if c is not None and 0 <= c < COG_UNAVAILABLE:
            heading = c

    if timestamp is not None and timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)

    return TelemetryIn(
        vessel_id=vessel_id,
        latitude=lat,
        longitude=lon,
        speed_knots=speed,
        heading_deg=heading,
        timestamp=timestamp,
        source=source,
        name=(name or None),
    )
