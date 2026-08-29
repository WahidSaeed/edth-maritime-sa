"""Track engine under unreliable AIS, with four-way gap classification.

Build plan Section 4A: "Normalise messages -> per-MMSI tracks -> interpolate
-> derive SOG/COG/ROT -> classify every gap. The classification is the point:
a gap is one of receiver-coverage, slot collision in dense traffic,
deliberate defensive silence by a manifested ship, or unexplained. Only the
last is an indicator. Encode the first three as explicit exculpatory
evidence so they appear in the report."

The classifier takes injectable context callbacks (coverage, traffic
density, manifest, corridor) so it is testable in isolation and so the same
engine runs on foreign historical AIS for development and Black Sea AIS live.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from .ais import AisFeed, AisPositionReport, AisStaticReport
from .geodesy import LatLon, angular_diff_deg, haversine_m, m_to_nm, velocity_from_positions
from .ledger import LedgerTerm, RejectedHypothesis, TermKind
from .weights import db as W, scale as W_scale

# A gap longer than this (seconds) is worth classifying. Class-A underway
# reporting is 2-10 s; terrestrial reception in the NW Black Sea is patchy, so
# we do not get excited until several minutes have passed.
DEFAULT_GAP_THRESHOLD_S = 15 * 60
# Interpolating across more than this just invents a track.
MAX_INTERP_GAP_S = 45 * 60


class GapClass(str, Enum):
    RECEIVER_COVERAGE = "receiver_coverage"     # exculpatory
    SLOT_COLLISION = "slot_collision"           # exculpatory
    DEFENSIVE_SILENCE = "defensive_silence"     # exculpatory (Black Sea inversion)
    UNEXPLAINED = "unexplained"                 # the only indicator


@dataclass(frozen=True, slots=True)
class TrackPoint:
    t: float
    pos: LatLon
    sog_kn: float | None
    cog_deg: float | None
    derived_sog_kn: float | None
    derived_cog_deg: float | None
    source: str  # "ais" | "interp"
    utc_second: int | None = None
    position_accuracy: bool | None = None
    raw_ref: str | None = None


@dataclass(slots=True)
class Gap:
    mmsi: int
    start_t: float
    end_t: float
    start_pos: LatLon
    end_pos: LatLon
    classification: GapClass
    rationale: str
    provenance: dict[str, Any] = field(default_factory=dict)

    @property
    def duration_s(self) -> float:
        return self.end_t - self.start_t

    @property
    def implied_speed_kn(self) -> float:
        if self.duration_s <= 0:
            return 0.0
        return m_to_nm(haversine_m(self.start_pos, self.end_pos)) / (self.duration_s / 3600.0)

    def rejected_hypotheses(self) -> list[RejectedHypothesis]:
        """The innocent explanations for this silence that were tested and failed.

        Only meaningful for an UNEXPLAINED gap -- that is the one classification
        that accuses, and so the one that owes an account of what it ruled out.
        The figures come from the same probes the classifier decided on.
        """

        if self.classification is not GapClass.UNEXPLAINED:
            return []

        prov = self.provenance
        mins = self.duration_s / 60.0
        out: list[RejectedHypothesis] = []

        if prov.get("manifest_fn_available"):
            out.append(
                RejectedHypothesis(
                    "the silence was declared defensive silence by a manifested transit",
                    f"MMSI {self.mmsi} has no active manifest row covering this window",
                    {"gap_minutes": round(mins, 1)},
                )
            )
        if prov.get("coverage_fn_available"):
            out.append(
                RejectedHypothesis(
                    "the silence was a terrestrial receiver-coverage hole",
                    f"P(poor coverage) {prov.get('coverage_poor_prob', 0.0):.2f} (< 0.60 threshold) and "
                    f"{prov.get('fraction_other_tracks_silent', 0.0):.0%} of nearby tracks were silent "
                    "in the same window (< 50%)",
                    {k: prov.get(k) for k in ("coverage_poor_prob", "fraction_other_tracks_silent")},
                )
            )
        if prov.get("density_fn_available"):
            out.append(
                RejectedHypothesis(
                    "the silence was VHF slot collision in dense traffic",
                    f"{prov.get('nearby_track_count', 0)} vessels within range during the gap "
                    "(< 25 needed for slot exhaustion)",
                    {"nearby_track_count": prov.get("nearby_track_count")},
                )
            )
        return out

    def ledger_term(self) -> LedgerTerm:
        """Turn the gap into an evidence-ledger term (build plan Section 4F)."""

        prov = {
            "gap_start": self.start_t,
            "gap_end": self.end_t,
            "duration_s": round(self.duration_s, 1),
            "implied_speed_kn": round(self.implied_speed_kn, 1),
            **self.provenance,
        }
        if self.classification is GapClass.UNEXPLAINED:
            # Scale with duration but cap: a long unexplained silence entering
            # the approach is the build plan's "+8 dB" example.
            db = min(
                W_scale("GAP_UNEXPLAINED", "cap"),
                W_scale("GAP_UNEXPLAINED", "base")
                + (self.duration_s / 60.0) / W_scale("GAP_UNEXPLAINED", "minutes_per_db"),
            )
            return LedgerTerm(
                f"unexplained AIS silence ({self.duration_s / 60:.0f} min)",
                round(db, 1),
                TermKind.INCRIMINATING,
                prov,
                key="GAP_UNEXPLAINED",
            )
        discounts = {
            GapClass.RECEIVER_COVERAGE: ("GAP_COVERAGE", "gap attributed to terrestrial receiver coverage"),
            GapClass.SLOT_COLLISION: ("GAP_SLOT_COLLISION", "gap attributed to VHF slot collision in dense traffic"),
            GapClass.DEFENSIVE_SILENCE: (
                "GAP_DEFENSIVE_SILENCE_MANIFESTED",
                "manifested transit going dark defensively (expected here)",
            ),
        }
        key, label = discounts[self.classification]
        return LedgerTerm(
            f"{label} ({self.duration_s / 60:.0f} min)",
            W(key),
            TermKind.EXCULPATORY,
            prov,
            key=key,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "mmsi": self.mmsi,
            "start_t": self.start_t,
            "end_t": self.end_t,
            "duration_s": round(self.duration_s, 1),
            "classification": self.classification.value,
            "rationale": self.rationale,
            "implied_speed_kn": round(self.implied_speed_kn, 1),
            "start_pos": [self.start_pos.lat, self.start_pos.lon],
            "end_pos": [self.end_pos.lat, self.end_pos.lon],
            "provenance": self.provenance,
        }


@dataclass(slots=True)
class Track:
    mmsi: int
    points: list[TrackPoint]
    gaps: list[Gap] = field(default_factory=list)
    static: AisStaticReport | None = None

    @property
    def first_t(self) -> float:
        return self.points[0].t

    @property
    def last_t(self) -> float:
        return self.points[-1].t

    @property
    def last_point(self) -> TrackPoint:
        return self.points[-1]

    def point_at(self, t: float) -> TrackPoint | None:
        """Linear interpolation between bracketing AIS fixes.

        Returns ``None`` outside the observed span or across a gap longer than
        :data:`MAX_INTERP_GAP_S` (we refuse to invent a position).
        """

        pts = self.points
        if t < pts[0].t or t > pts[-1].t:
            return None
        lo, hi = 0, len(pts) - 1
        while lo + 1 < hi:
            mid = (lo + hi) // 2
            if pts[mid].t <= t:
                lo = mid
            else:
                hi = mid
        a, b = pts[lo], pts[hi]
        if b.t - a.t > MAX_INTERP_GAP_S:
            return None
        if b.t == a.t:
            return a
        f = (t - a.t) / (b.t - a.t)
        lat = a.pos.lat + f * (b.pos.lat - a.pos.lat)
        lon = a.pos.lon + f * (b.pos.lon - a.pos.lon)
        sog = None if a.derived_sog_kn is None else a.derived_sog_kn
        cog = None if a.derived_cog_deg is None else a.derived_cog_deg
        return TrackPoint(t, LatLon(lat, lon), sog, cog, sog, cog, "interp")

    def unexplained_gaps(self) -> list[Gap]:
        return [g for g in self.gaps if g.classification is GapClass.UNEXPLAINED]

    def to_dict(self) -> dict[str, Any]:
        lp = self.last_point
        return {
            "mmsi": self.mmsi,
            "n_points": len(self.points),
            "first_t": self.first_t,
            "last_t": self.last_t,
            "last_pos": [lp.pos.lat, lp.pos.lon],
            "last_sog_kn": lp.derived_sog_kn,
            "last_cog_deg": lp.derived_cog_deg,
            "gaps": [g.to_dict() for g in self.gaps],
            "static": None
            if self.static is None
            else {
                "imo": self.static.imo,
                "name": self.static.name,
                "loa_m": self.static.loa_m,
                "beam_m": self.static.beam_m,
            },
        }


# Context callbacks. Defaults are conservative no-ops so the engine runs
# standalone; the pipeline wires in real implementations.
CoverageFn = Callable[[LatLon, float], float]          # -> P(poor coverage) in [0,1]
DensityFn = Callable[[LatLon, float, int], int]        # -> count of *other* tracks nearby
ManifestSilenceFn = Callable[[int, float, LatLon], bool]  # -> manifested & silence is expected


@dataclass(slots=True)
class TrackEngine:
    gap_threshold_s: float = DEFAULT_GAP_THRESHOLD_S
    coverage_fn: CoverageFn | None = None
    density_fn: DensityFn | None = None
    manifest_silence_fn: ManifestSilenceFn | None = None

    def build(self, feed: AisFeed) -> dict[int, Track]:
        statics = feed.static_by_mmsi()
        tracks: dict[int, Track] = {}
        for mmsi, reports in feed.by_mmsi().items():
            pts = self._to_points(reports)
            if not pts:
                continue
            tr = Track(mmsi=mmsi, points=pts, static=statics.get(mmsi))
            tracks[mmsi] = tr
        for tr in tracks.values():
            tr.gaps = self._classify_gaps(tr, tracks)
        return tracks

    # -- kinematics -----------------------------------------------------

    @staticmethod
    def _to_points(reports: list[AisPositionReport]) -> list[TrackPoint]:
        clean: list[AisPositionReport] = []
        last_t = None
        for r in sorted(reports, key=lambda x: x.t):
            if last_t is not None and r.t == last_t:
                continue  # drop exact-duplicate timestamps
            clean.append(r)
            last_t = r.t
        out: list[TrackPoint] = []
        for i, r in enumerate(clean):
            d_sog = d_cog = None
            if i > 0:
                prev = clean[i - 1]
                if r.t > prev.t:
                    try:
                        d_sog, d_cog = velocity_from_positions(prev.pos, prev.t, r.pos, r.t)
                    except ValueError:
                        pass
            out.append(
                TrackPoint(
                    t=r.t,
                    pos=r.pos,
                    sog_kn=r.sog_kn,
                    cog_deg=r.cog_deg,
                    derived_sog_kn=d_sog if d_sog is not None else r.sog_kn,
                    derived_cog_deg=d_cog if d_cog is not None else r.cog_deg,
                    source="ais",
                    utc_second=r.utc_second,
                    position_accuracy=r.position_accuracy,
                    raw_ref=r.raw_ref,
                )
            )
        return out

    # -- gap classification (the point) -------------------------------

    def _classify_gaps(self, track: Track, all_tracks: dict[int, Track]) -> list[Gap]:
        gaps: list[Gap] = []
        pts = track.points
        for a, b in zip(pts, pts[1:]):
            dt = b.t - a.t
            if dt <= self.gap_threshold_s:
                continue
            cls, why, prov = self._explain_gap(track.mmsi, a, b, all_tracks)
            gaps.append(Gap(track.mmsi, a.t, b.t, a.pos, b.pos, cls, why, prov))
        return gaps

    def _explain_gap(
        self,
        mmsi: int,
        a: TrackPoint,
        b: TrackPoint,
        all_tracks: dict[int, Track],
    ) -> tuple[GapClass, str, dict[str, Any]]:
        """Attribute one silence to a cause, recording every test either way.

        The decision order below is the build plan's and does not change. What
        changed is that all four probes run before any of them returns: a
        rationale that only carries the test that fired cannot say what was
        considered and rejected, and "considered and rejected" is the half of
        the evidence card that keeps it honest.
        """

        mid_t = 0.5 * (a.t + b.t)
        mid_pos = LatLon(0.5 * (a.pos.lat + b.pos.lat), 0.5 * (a.pos.lon + b.pos.lon))

        manifested = bool(self.manifest_silence_fn and self.manifest_silence_fn(mmsi, mid_t, mid_pos))
        cov = self.coverage_fn(mid_pos, mid_t) if self.coverage_fn else 0.0
        others_silent = self._fraction_silent(mmsi, a.t, b.t, all_tracks)
        density = self.density_fn(mid_pos, mid_t, mmsi) if self.density_fn else 0

        prov: dict[str, Any] = {
            "probe_t": mid_t,
            "probe_pos": [mid_pos.lat, mid_pos.lon],
            "manifested": manifested,
            "coverage_poor_prob": round(cov, 2),
            "fraction_other_tracks_silent": round(others_silent, 2),
            "nearby_track_count": density,
            "coverage_fn_available": self.coverage_fn is not None,
            "density_fn_available": self.density_fn is not None,
            "manifest_fn_available": self.manifest_silence_fn is not None,
        }

        # 1. Defensive silence by a manifested ship. Checked first: build plan
        #    Section 0 says this is the *normal* case in the Odesa approach.
        if manifested:
            return (
                GapClass.DEFENSIVE_SILENCE,
                "MMSI is on the declared transit manifest; going dark in the corridor is expected here",
                prov,
            )

        # 2. Receiver-coverage: known-poor coverage, or a fleet-wide dropout at
        #    the same time (many other tracks also silent -> not this hull).
        if cov >= 0.6 or others_silent >= 0.5:
            return (
                GapClass.RECEIVER_COVERAGE,
                f"terrestrial coverage poor here (p={cov:.2f}) / {others_silent:.0%} of nearby tracks silent in the same window",
                prov,
            )

        # 3. Slot collision: dense traffic during the gap starves VHF slots.
        if density >= 25:
            return (
                GapClass.SLOT_COLLISION,
                f"{density} vessels within range during the gap; VHF slot exhaustion is plausible",
                prov,
            )

        # 4. Nothing exculpates it.
        return (
            GapClass.UNEXPLAINED,
            "no coverage, density, or manifest explanation for the silence",
            prov,
        )

    @staticmethod
    def _fraction_silent(
        mmsi: int, t0: float, t1: float, all_tracks: dict[int, Track], radius_nm: float = 40.0
    ) -> float:
        """Fraction of nearby tracks that also had no fix during [t0, t1]."""

        ref = None
        for tr in all_tracks.values():
            if tr.mmsi != mmsi:
                continue
            ref = tr.point_at(t0) or (tr.points[0] if tr.points else None)
        if ref is None:
            return 0.0
        near = 0
        silent = 0
        for tr in all_tracks.values():
            if tr.mmsi == mmsi or not tr.points:
                continue
            anchor = tr.point_at(t0)
            if anchor is None:
                # Track exists in the window but has no interpolatable fix at t0.
                if tr.first_t <= t1 and tr.last_t >= t0:
                    near += 1
                    if not any(t0 < p.t < t1 for p in tr.points):
                        silent += 1
                continue
            if m_to_nm(haversine_m(anchor.pos, ref.pos)) > radius_nm:
                continue
            near += 1
            if not any(t0 < p.t < t1 for p in tr.points):
                silent += 1
        return silent / near if near else 0.0
