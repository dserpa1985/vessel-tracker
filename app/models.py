from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from pydantic import BaseModel, Field, field_validator


class TelemetryIn(BaseModel):
    vessel_id: str = Field(min_length=1, max_length=64)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    speed_knots: Optional[float] = Field(default=None, ge=0, le=200)
    heading_deg: Optional[float] = Field(default=None, ge=0, le=360)
    timestamp: Optional[datetime] = None
    source: str = Field(default="api", min_length=1, max_length=32)
    name: Optional[str] = Field(default=None, max_length=128)

    @field_validator("heading_deg")
    @classmethod
    def _wrap_heading(cls, v: Optional[float]) -> Optional[float]:
        return None if v is None else v % 360.0

    @field_validator("vessel_id", "source")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("must not be blank")
        return v

    @field_validator("name")
    @classmethod
    def _name(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        v = v.strip().strip("@").strip()
        return v or None

    @field_validator("timestamp")
    @classmethod
    def _tz(cls, v: Optional[datetime]) -> Optional[datetime]:
        if v is not None and v.tzinfo is None:
            v = v.replace(tzinfo=timezone.utc)
        return v


class TelemetryOut(BaseModel):
    id: int
    vessel_id: str
    name: Optional[str] = None
    timestamp: str
    received_at: str
    latitude: float
    longitude: float
    speed_knots: Optional[float] = None
    heading_deg: Optional[float] = None
    source: str
    status: str
    reasons: list[str]
