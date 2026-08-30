"""Deterministic replay clock (§4 / §9.4 / P5). No wall-clock in scoring.

Seeking is server-authoritative: the clock is set here, all queries resolve
against it. Scrubbing backwards must produce identical verdicts to the forward
pass over the same t.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from ..config import thresholds


@dataclass
class ReplayClock:
    t_start: datetime
    t_end: datetime
    t: datetime = field(init=False)
    playing: bool = False
    rate: int = field(default=0)

    def __post_init__(self) -> None:
        self.t = self.t_start
        if not self.rate:
            self.rate = int(thresholds().replay.default_rate)

    def seek(self, t: datetime) -> datetime:
        self.t = max(self.t_start, min(t, self.t_end))
        return self.t

    def set_rate(self, rate: int) -> int:
        allowed = list(thresholds().replay.rates)
        self.rate = rate if rate in allowed else allowed[0]
        return self.rate

    def advance_wall(self, wall_seconds: float) -> datetime:
        """Advance the replay clock by rate * wall_seconds (used by a ticker)."""
        if self.playing:
            self.t = min(self.t_end, self.t + timedelta(seconds=self.rate * wall_seconds))
            if self.t >= self.t_end:
                self.playing = False
        return self.t

    def state(self) -> dict:
        span = (self.t_end - self.t_start).total_seconds() or 1.0
        return {"t": _iso(self.t), "t_start": _iso(self.t_start), "t_end": _iso(self.t_end),
                "playing": self.playing, "rate": self.rate,
                "fraction": round((self.t - self.t_start).total_seconds() / span, 4)}


def _iso(t: datetime) -> str:
    return t.isoformat().replace("+00:00", "Z")
