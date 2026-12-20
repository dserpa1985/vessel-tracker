"""Settings read from environment variables. Secrets are never logged."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field

# aisstream.io bounding box format: list of boxes, each [[lat, lon], [lat, lon]] (opposite corners).
DEFAULT_AIS_BBOX: list = [[[29.80, -91.35], [29.60, -91.05]]]  # Morgan City / Berwick Bay / Atchafalaya


def _float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    return float(raw) if raw not in (None, "") else default


def parse_bbox(raw: str | None) -> list:
    """Parse AIS_BBOX.

    Accepted forms:
      * empty/None -> default Morgan City box
      * "lat1,lon1,lat2,lon2" (one box); several boxes separated by ';'
      * JSON in aisstream format: [[[lat,lon],[lat,lon]], ...] or a single [[lat,lon],[lat,lon]]
    Raises ValueError on malformed input or out-of-range coordinates.
    """
    if raw is None or raw.strip() == "":
        return [list(map(list, b)) for b in DEFAULT_AIS_BBOX]
    raw = raw.strip()
    boxes: list
    if raw.startswith("["):
        data = json.loads(raw)
        if (isinstance(data, list) and len(data) == 2 and all(isinstance(p, list) and len(p) == 2
                                                                and all(isinstance(v, (int, float)) for v in p)
                                                                for p in data)):
            data = [data]
        boxes = data
    else:
        boxes = []
        for part in raw.split(";"):
            part = part.strip()
            if not part:
                continue
            nums = [float(x) for x in part.split(",")]
            if len(nums) != 4:
                raise ValueError("AIS_BBOX box must have 4 numbers: lat1,lon1,lat2,lon2")
            boxes.append([[nums[0], nums[1]], [nums[2], nums[3]]])
    if not boxes:
        raise ValueError("AIS_BBOX contains no boxes")
    out = []
    for box in boxes:
        if not (isinstance(box, list) and len(box) == 2):
            raise ValueError("Each AIS_BBOX box must be two [lat, lon] corners")
        corners = []
        for lat, lon in box:
            lat, lon = float(lat), float(lon)
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise ValueError("AIS_BBOX coordinate out of range")
            corners.append([lat, lon])
        out.append(corners)
    return out


@dataclass
class Settings:
    db_path: str = "data/vessels.sqlite3"
    data_source: str = "simulator"  # simulator | aisstream | none
    sim_interval_seconds: float = 2.0
    speed_alert_knots: float = 35.0
    heading_change_alert_deg: float = 45.0
    aisstream_api_key: str | None = field(default=None, repr=False)  # never in repr/logs
    ais_bbox: list = field(default_factory=lambda: parse_bbox(None))
    aisstream_url: str = "wss://stream.aisstream.io/v0/stream"
    aisstream_proxy: str = "auto"  # auto (use HTTPS_PROXY env) | none | explicit proxy URL
    spatialite_path: str | None = None
    ai_advisory_enabled: bool = False

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            db_path=os.environ.get("DB_PATH", "data/vessels.sqlite3"),
            data_source=os.environ.get("DATA_SOURCE", "simulator").strip().lower() or "simulator",
            sim_interval_seconds=_float("SIM_INTERVAL_SECONDS", 2.0),
            speed_alert_knots=_float("SPEED_ALERT_KNOTS", 35.0),
            heading_change_alert_deg=_float("HEADING_CHANGE_ALERT_DEG", 45.0),
            aisstream_api_key=(os.environ.get("AISSTREAM_API_KEY") or None),
            ais_bbox=parse_bbox(os.environ.get("AIS_BBOX")),
            aisstream_url=os.environ.get("AISSTREAM_URL", "wss://stream.aisstream.io/v0/stream"),
            aisstream_proxy=os.environ.get("AISSTREAM_PROXY", "auto").strip() or "auto",
            spatialite_path=os.environ.get("SPATIALITE_PATH") or None,
            ai_advisory_enabled=os.environ.get("AI_ADVISORY_ENABLED", "false").lower() in ("1", "true", "yes"),
        )

    def effective_source(self) -> str:
        """Which feed actually runs. aisstream requires DATA_SOURCE=aisstream AND a key."""
        if self.data_source == "aisstream":
            return "aisstream" if self.aisstream_api_key else "none"
        if self.data_source in ("simulator", "none"):
            return self.data_source
        return "none"
