"""In-memory demo world. Loads a scenario or a recorded golden window, holds a
server-authoritative ReplayClock (§9.4), runs the pipeline at the clock's t, and
caches verdicts + cards. Offline, deterministic. Live mode = replay with t=now.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from ..adapters.featherless import FeatherlessAdapter, template_explanation
from ..adapters.live import get_feed
from ..evidence.card import EvidenceCard, inputs_digest
from ..ingest.manifest import Manifest
from ..pipeline import PipelineResult, VesselInput, run_pipeline
from ..replay.golden import list_windows, load_vessel_inputs, window_meta
from ..replay.player import ReplayClock
from ..tracks.builder import detect_gaps, build_track
from ..validation.scenarios import ALL

_llm = FeatherlessAdapter()
GOLDEN_PREFIX = "golden:"
LIVE = "live"


def _mid(m: int) -> int:
    return int(str(m)[:3]) if len(str(m)) == 9 else 0


def scenario_names() -> list[str]:
    names = list(ALL) + [GOLDEN_PREFIX + w for w in list_windows()]
    if get_feed() is not None:
        names.insert(0, LIVE)
    return names


def _ship_class(ship_type: int | None) -> str:
    if ship_type is None:
        return "unknown"
    if 60 <= ship_type <= 69:
        return "passenger"
    if 70 <= ship_type <= 79:
        return "cargo"
    if 80 <= ship_type <= 89:
        return "tanker"
    if ship_type == 30:
        return "fishing"
    if ship_type in (31, 32, 52):
        return "tug"
    if 40 <= ship_type <= 49:
        return "hsc"
    if ship_type == 35:
        return "military"
    if ship_type in (36, 37):
        return "pleasure"
    if ship_type in (50, 51, 53, 54, 55, 58):
        return "special"
    return "other"


@dataclass
class World:
    scenario: str = "regional"
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def __post_init__(self) -> None:
        self.load(self.scenario)

    # -- loading -------------------------------------------------------------
    @property
    def is_live(self) -> bool:
        return self.scenario == LIVE

    @property
    def is_golden(self) -> bool:
        return self.scenario.startswith(GOLDEN_PREFIX)

    @property
    def at(self) -> datetime:
        return self.clock.t

    def load(self, scenario: str) -> str:
        if scenario == LIVE:
            if get_feed() is None:
                raise KeyError("live feed not running (LIVE=1 + AISSTREAM_API_KEY)")
            with self._lock:
                self.scenario = LIVE
                self.window_id = "live:aisstream"
                self._manifest = Manifest([])
                self._refresh_live_locked()
            return self.window_id

        if scenario.startswith(GOLDEN_PREFIX):
            window = scenario[len(GOLDEN_PREFIX):]
            vessels, t0, t1 = load_vessel_inputs(window)
            wid = window
        elif scenario in ALL:
            wid, vessels, at = ALL[scenario]()
            all_t = [m.received_at for v in vessels for m in v.messages]
            t0, t1 = min(all_t), max(all_t)
        else:
            raise KeyError(scenario)

        with self._lock:
            self.scenario = scenario
            self.window_id = wid
            self.vessels: dict[int, VesselInput] = {v.mmsi: v for v in vessels}
            self._vlist = vessels
            self.clock = ReplayClock(t0, t1)
            if scenario in ALL:
                self.clock.seek(at)
            self._manifest = _safe_manifest()
            self._event_marks: list[dict] | None = None   # computed lazily
            self._recompute()
        return wid

    def _refresh_live_locked(self) -> None:
        feed = get_feed()
        pos, statics, now = feed.snapshot()
        vessels = [VesselInput(mmsi=m, messages=msgs, static=statics.get(m), flag=_mid(m))
                   for m, msgs in pos.items() if msgs]
        self.vessels = {v.mmsi: v for v in vessels}
        self._vlist = vessels
        all_t = [m.received_at for v in vessels for m in v.messages]
        t0 = min(all_t) if all_t else now
        self.clock = ReplayClock(t0, now)
        self.clock.seek(now)
        self._recompute()
        self._event_marks = []   # no scrubber events in live mode

    def refresh(self) -> None:
        if self.is_live:
            with self._lock:
                self._refresh_live_locked()

    # -- clock ------------------------------------------------------------
    def seek(self, t: datetime) -> datetime:
        if self.is_live:
            return self.clock.t
        with self._lock:
            self.clock.seek(t)
            self._recompute()
        return self.clock.t

    def play(self, playing: bool, rate: int | None = None) -> dict:
        with self._lock:
            self.clock.playing = playing and not self.is_live
            if rate is not None:
                self.clock.set_rate(rate)
        return self.clock.state()

    def tick(self, wall_seconds: float) -> dict:
        if self.is_live or not self.clock.playing:
            return self.clock.state()
        with self._lock:
            self.clock.advance_wall(wall_seconds)
            self._recompute()
        return self.clock.state()

    # -- pipeline ------------------------------------------------------
    def _recompute(self) -> None:
        self._results: dict[int, PipelineResult] = {
            r.mmsi: r for r in run_pipeline(self._vlist, self.at, manifest=self._manifest)
        }

    def event_marks(self) -> list[dict]:
        """Verdict transitions across the window, for the scrubber (§9.4).
        Computed lazily + cached (a full pass is 26 pipeline runs)."""
        if self._event_marks is not None:
            return self._event_marks
        with self._lock:
            if self._event_marks is not None:
                return self._event_marks
            marks: list[dict] = []
            t0, t1 = self.clock.t_start, self.clock.t_end
            span = (t1 - t0).total_seconds()
            # scrubber marks are for the curated synthetic scenarios; skip the
            # expensive full-window sweep on large recorded captures
            if span > 0 and len(self._vlist) <= 120:
                steps = 16
                prev: dict[int, str] = {}
                for i in range(steps + 1):
                    at = t0 + timedelta(seconds=span * i / steps)
                    for r in run_pipeline(self._vlist, at, manifest=self._manifest):
                        v = r.result.verdict.value
                        if r.mmsi in prev and prev[r.mmsi] != v and v != "TRUSTED":
                            marks.append({"t": at.isoformat().replace("+00:00", "Z"),
                                          "fraction": round(i / steps, 4), "mmsi": r.mmsi,
                                          "kind": "verdict", "to": v})
                        prev[r.mmsi] = v
            self._event_marks = marks[:40]
        return self._event_marks

    # -- queries ---------------------------------------------------------
    def results(self) -> list[PipelineResult]:
        return list(self._results.values())

    def vessel_summary(self) -> list[dict]:
        out = []
        for mmsi, r in self._results.items():
            v = self.vessels[mmsi]
            fx = [m.to_fix() for m in v.messages if m.has_position and m.received_at <= self.at]
            if not fx:
                continue
            last = fx[-1]
            course = last.cog_deg
            if course is None and len(fx) >= 2:
                from ..geo import initial_bearing_deg
                course = initial_bearing_deg(fx[-2].lonlat, last.lonlat)
            st = v.static.ship_type if v.static else None
            out.append({
                "mmsi": mmsi, "name": v.static.name if v.static else None,
                "lon": last.lon, "lat": last.lat, "cog": course, "heading": last.heading_deg,
                "sog_kn": last.sog_kn, "ship_type": st, "ship_class": _ship_class(st),
                "n_fixes": len(fx), "verdict": r.result.verdict.value,
                "posterior_p": r.result.posterior.posterior_p,
                "posterior_db": r.result.posterior.posterior_db,
                "observability": r.result.observability.value,
            })
        return out

    def track(self, mmsi: int) -> dict:
        v = self.vessels[mmsi]
        fx = [m.to_fix() for m in v.messages if m.has_position and m.received_at <= self.at]
        return {"type": "Feature",
                "geometry": {"type": "LineString", "coordinates": [[f.lon, f.lat] for f in fx]},
                "properties": {"mmsi": mmsi, "fixes": [
                    {"t": f.t.isoformat(), "lon": f.lon, "lat": f.lat, "sog_kn": f.sog_kn,
                     "cog_deg": f.cog_deg, "msg_id": f.msg_id} for f in fx]}}

    def card(self, mmsi: int) -> dict:
        r = self._results[mmsi]
        return EvidenceCard(mmsi, self.at, r.result, inputs_digest(r.source_refs)).to_dict()

    def explanation(self, mmsi: int) -> dict:
        card = self.card(mmsi)
        return {"mmsi": mmsi, "text": _llm.render_explanation(card),
                "rendered_by": "llm" if _llm.available() else "template",
                "fallback_text": template_explanation(card)}

    def queue(self, limit: int = 20) -> dict:
        rs = self.results()
        ranked = sorted([r for r in rs if r.result.verdict.value in
                         ("POSITION_FABRICATED", "IDENTITY_ANOMALY", "ENV_DEGRADED")],
                        key=lambda r: (-r.result.posterior.posterior_p, r.result.observability.value))[:limit]
        abstains = [r for r in rs if r.result.verdict.value == "ABSTAIN"]
        return {"ranked": [self._row(r) for r in ranked],
                "abstain": [self._row(r) for r in abstains]}

    def _row(self, r: PipelineResult) -> dict:
        return {"mmsi": r.mmsi, "verdict": r.result.verdict.value,
                "posterior_p": r.result.posterior.posterior_p,
                "observability": r.result.observability.value,
                "decision_row": r.result.decision_row, "gap_class": r.gap_class}

    def gaps(self) -> list[dict]:
        out = []
        for mmsi, v in self.vessels.items():
            tr = build_track(mmsi, [m for m in v.messages if m.received_at <= self.at], v.static)
            for g in detect_gaps(tr, now=self.at):
                out.append({"mmsi": mmsi, "gap_start": g.gap_start.isoformat(),
                            "gap_end": g.gap_end.isoformat() if g.gap_end else None,
                            "duration_s": g.duration_s})
        return out

    def manifest_active(self) -> list[dict]:
        return [{"mmsi": e.mmsi, "vessel_name": e.vessel_name, "direction": e.direction,
                 "port": e.port, "corridor_id": e.corridor_id, "provenance": e.provenance,
                 "declared_from": e.declared_from.isoformat(), "declared_until": e.declared_until.isoformat()}
                for e in self._manifest.active_at(self.at)]

    def replay_state(self) -> dict:
        s = self.clock.state()
        s["events"] = self._event_marks or []   # [] until /api/replay/events is fetched
        s["window_id"] = self.window_id
        return s

    def window_meta(self) -> dict:
        return window_meta(self.window_id) if self.is_golden else {}


def _safe_manifest() -> Manifest:
    try:
        return Manifest()
    except Exception:
        return Manifest([])


WORLD = World()
