"""Deterministic simulator for three demo vessels around Morgan City / Berwick Bay, LA."""
from __future__ import annotations

import asyncio
import logging
import math
from dataclasses import dataclass

from .models import TelemetryIn

log = logging.getLogger(__name__)

NM_PER_DEG_LAT = 60.0


@dataclass
class SimVessel:
    vessel_id: str
    name: str
    lat: float
    lon: float
    speed: float
    heading: float
    turn_per_tick: float = 0.0
    sharp_turn_every: int = 0   # every N ticks turn by sharp_turn_deg (demonstrates heading alert)
    sharp_turn_deg: float = 0.0


def default_fleet() -> list[SimVessel]:
    return [
        # Slow patrol loop on Berwick Bay: gentle 6°/tick turns -> OK.
        SimVessel("SIM-BERWICK", "Berwick Bay Tug (sim)", 29.6950, -91.2080, 8.0, 0.0, turn_per_tick=6.0),
        # Fast crew boat: 38 kn > 35 kn -> ALERT on every point.
        SimVessel("SIM-CREWBOAT", "Atchafalaya Crew Boat (sim)", 29.7150, -91.1900, 38.0, 90.0, turn_per_tick=8.0),
        # Barge tow that does a 90° turn every 10 ticks -> periodic heading-change ALERT.
        SimVessel("SIM-BARGE", "Lower Atchafalaya Barge (sim)", 29.6750, -91.2300, 6.0, 180.0,
                  sharp_turn_every=10, sharp_turn_deg=90.0),
    ]


class Simulator:
    def __init__(self, service, interval: float = 2.0, time_scale: float = 20.0,
                 fleet: list[SimVessel] | None = None):
        self.service = service
        self.interval = interval
        self.time_scale = time_scale  # sim seconds per real second, so motion is visible on the map
        self.fleet = fleet or default_fleet()
        self.tick_count = 0
        self._stop = asyncio.Event()

    def step(self) -> list[TelemetryIn]:
        self.tick_count += 1
        dt_h = self.interval * self.time_scale / 3600.0
        out = []
        for v in self.fleet:
            if v.sharp_turn_every and self.tick_count % v.sharp_turn_every == 0:
                v.heading = (v.heading + v.sharp_turn_deg) % 360
            else:
                v.heading = (v.heading + v.turn_per_tick) % 360
            dist_nm = v.speed * dt_h
            rad = math.radians(v.heading)
            v.lat += dist_nm * math.cos(rad) / NM_PER_DEG_LAT
            v.lon += dist_nm * math.sin(rad) / (NM_PER_DEG_LAT * math.cos(math.radians(v.lat)))
            out.append(TelemetryIn(vessel_id=v.vessel_id, name=v.name, latitude=round(v.lat, 6),
                                   longitude=round(v.lon, 6), speed_knots=v.speed,
                                   heading_deg=round(v.heading, 1), source="simulator"))
        return out

    def stop(self) -> None:
        self._stop.set()

    async def run(self) -> None:
        log.info("simulator started (%d vessels, every %.1fs)", len(self.fleet), self.interval)
        while not self._stop.is_set():
            for t in self.step():
                try:
                    await self.service.ingest(t)
                except Exception:
                    log.exception("simulator ingest failed")
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=self.interval)
            except asyncio.TimeoutError:
                pass
