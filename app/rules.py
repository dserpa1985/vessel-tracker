"""Deterministic, authoritative anomaly rules. No AI influences these decisions."""
from __future__ import annotations

from dataclasses import dataclass, field

SPEED_ALERT_KNOTS = 35.0
HEADING_CHANGE_ALERT_DEG = 45.0


def heading_delta(a: float, b: float) -> float:
    """Shortest circular angular difference in degrees, in [0, 180]."""
    d = abs((a - b) % 360.0)
    return 360.0 - d if d > 180.0 else d


@dataclass
class RuleResult:
    status: str = "OK"
    reasons: list[str] = field(default_factory=list)


def evaluate(speed_knots: float | None, heading_deg: float | None, previous_heading_deg: float | None,
             speed_limit: float = SPEED_ALERT_KNOTS,
             heading_limit: float = HEADING_CHANGE_ALERT_DEG) -> RuleResult:
    """speed > limit => ALERT (equal is OK). Heading change > limit vs previous point => ALERT.

    If there is no previous point, or either heading is unknown, the heading rule is not applied.
    """
    res = RuleResult()
    if speed_knots is not None and speed_knots > speed_limit:
        res.reasons.append(f"speed {speed_knots:.1f} kn > {speed_limit:.1f} kn")
    if heading_deg is not None and previous_heading_deg is not None:
        delta = heading_delta(heading_deg, previous_heading_deg)
        if delta > heading_limit:
            res.reasons.append(f"heading change {delta:.1f}° > {heading_limit:.1f}°")
    if res.reasons:
        res.status = "ALERT"
    return res
