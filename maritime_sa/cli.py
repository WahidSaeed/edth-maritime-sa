"""Command-line entry point: run the whole scenario without a browser.

    python -m maritime_sa.cli demo              # seeded scenario, offline
    python -m maritime_sa.cli demo --live       # live feeds, window ending now
    python -m maritime_sa.cli demo --at 2026-03-14T02:00Z   # archived window
    python -m maritime_sa.cli record --for 15m  # record live AIS for replay
    python -m maritime_sa.cli sources           # what each data layer can reach
    python -m maritime_sa.cli forensic          # build + verify the incident package
    python -m maritime_sa.cli retro             # retro-validation metrics
    python -m maritime_sa.cli retro --month     # the same over the 30-day demo month
    python -m maritime_sa.cli serve             # uvicorn on :8000

``demo`` defaults to the seeded synthetic scenario so the tool still runs
with no keys and no network. ``--live`` and ``--at`` switch it onto the real
connectors in :mod:`maritime_sa.sources`, and print the per-layer provenance
first -- what was real, what was archived, and what degraded -- because a
thin real picture and a complete simulated one must never look alike.
"""

from __future__ import annotations

import argparse
import json
import sys

from .forensic import EXPORTS
from .pdfcard import write_card_pdf
from .pipeline import evidence_card, run_forensic, run_watch
from .retro import run_month_retro, run_retro
from .scenario import (
    build_archive_scene,
    build_live_scene,
    build_watch_scene,
    historical_incident,
)


def _duration(text: str) -> float:
    """Parse ``90``, ``15m``, ``6h`` or ``2d`` into seconds."""

    text = text.strip().lower()
    units = {"s": 1, "m": 60, "h": 3600, "d": 86400}
    if text and text[-1] in units:
        return float(text[:-1]) * units[text[-1]]
    return float(text)


def _build_bundle(args: argparse.Namespace):
    """Pick the scene source from the flags: seeded, live, or archived."""

    manifest = getattr(args, "manifest", None)
    if getattr(args, "at", None):
        return build_archive_scene(args.at, window_s=_duration(args.window), manifest_path=manifest)
    if getattr(args, "live", False):
        return build_live_scene(listen_s=_duration(args.listen), manifest_path=manifest)
    return build_watch_scene()


def _demo(args: argparse.Namespace) -> int:
    bundle = _build_bundle(args)
    if bundle.provenance is not None:
        print("\n" + bundle.provenance.render())
        if not bundle.scene.contacts:
            print("\nNo contacts in this window. With the AIS layer degraded that is the "
                  "expected result, not a clear sea -- see the provenance above.")
            return 0
    result = run_watch(bundle.scene, bundle.feed)
    pr = result.prioritisation

    print(f"\n{bundle.scene.aoi_name.upper()} -- watch mode  (now = {int(bundle.scene.now)})")
    print(f"{len(bundle.scene.contacts)} contacts, {len(pr.queue)} in the dispatch queue, "
          f"{len(pr.suppressed)} suppressed\n")
    print(f"{'#':>2}  {'contact':<16} {'P':>5} {'dB':>6}  {'action':<20} {'deadline':>9}  kinds")
    print("-" * 92)
    for q in pr.queue:
        dl = "" if q.seconds_to_deadline is None else f"{int(q.seconds_to_deadline)}s"
        flag = " !" if q.time_critical and not q.action_feasible else ""
        ab = " ABSTAIN" if q.abstain else ""
        print(f"{q.rank:>2}  {q.contact_id:<16} {q.p_threat:>5.2f} {q.posterior_db:>+6.1f}  "
              f"{q.recommended_action.value:<20} {dl:>9}  {','.join(q.indicator_kinds)}{flag}{ab}")
    if pr.monitoring:
        print("\nmonitoring (no action pending -- includes contacts the system chose NOT to alert on):")
        for q in pr.monitoring:
            print(f"    {q.contact_id:<16} P={q.p_threat:.2f} {q.posterior_db:>+6.1f} dB  "
                  f"{','.join(q.indicator_kinds)}  -- {q.rationale[0] if q.rationale else ''}")
    if pr.suppressed:
        print("\nsuppressed (feasibility-gated or restrained):")
        for q in pr.suppressed:
            print(f"    {q.contact_id:<16} {q.recommended_action.value:<20} "
                  f"{'infeasible' if not q.action_feasible else 'restrained'}  -- {q.rationale[0] if q.rationale else ''}")

    cards = args.cards or [q.contact_id for q in pr.queue[:3]]
    for cid in cards:
        print("\n" + evidence_card(result, cid))
    if args.card_pdf:
        # Same cards, same text, one file each -- what gets attached to the
        # escalation mail. The filename carries the scene instant, so two
        # exports of one hull from different windows do not overwrite.
        for cid in cards:
            try:
                print(f"  wrote {write_card_pdf(result, cid, args.card_pdf)}")
            except KeyError:
                # `--cards` takes ids on trust and the text card tolerates an
                # unknown one; exporting a page about a hull that was not in
                # the window would not be tolerable, so say so and continue.
                print(f"  no PDF for {cid}: not a contact in this window")

    if args.json:
        print("\n--- JSON ---")
        print(json.dumps(result.to_dict(), indent=2, default=str))
    return 0


def _forensic(args: argparse.Namespace) -> int:
    scene, incident, s1 = historical_incident()
    pkg = run_forensic(scene, incident, s1)
    print(f"\nFORENSIC PACKAGE  {incident.incident_id}  ({incident.kind.value})")
    print(f"  victim: {incident.victim_name}  at {incident.pos.lat:.3f},{incident.pos.lon:.3f}  t={int(incident.t)}")
    print(f"  nearby contacts (<=10 nm, prev hour): {len(pkg.nearby_contacts)}")
    print(f"  camera stills: {len(pkg.camera_stills)}   Sentinel-1 passes: {len(pkg.sentinel1)}")
    print(f"  NAVTEX in force: {len(pkg.navtex_in_force)}   indicator timeline: {len(pkg.indicator_timeline)}")
    print(f"  raw evidence hashes: {len(pkg.raw_evidence_hashes)}")
    print(f"  signature: {pkg.signature[:60]}...  valid={pkg.verify()}")
    print("\n  GNSS interference at incident: "
          f"mean={pkg.gnss_interference['mean']} var={pkg.gnss_interference['variance']} "
          f"present={pkg.gnss_interference['present']} unknown={pkg.gnss_interference['unknown']}")
    print("\n  STATEMENT OF LIMITS")
    for lim in pkg.limits:
        print(f"    - {lim}")
    if args.export:
        doc = EXPORTS[args.export](pkg)
        print(f"\n--- EXPORT: {args.export} ---")
        print(json.dumps(doc, indent=2, default=str))
    return 0


def _retro(args: argparse.Namespace) -> int:
    if args.month:
        # Thirty scored days: the fourteen planted cases, and the sixteen with
        # nothing on them that the false-alarm rate is measured against.
        month = run_month_retro()
        print("\n" + month.render())
        if args.json:
            print("\n--- JSON ---")
            print(json.dumps(month.to_dict(), indent=2, default=str))
        return 0 if month.ok else 1

    report = run_retro()
    print("\n" + report.render())
    if args.json:
        print("\n--- JSON ---")
        print(json.dumps(report.to_dict(), indent=2, default=str))
    return 0 if report.n_pass == len(report.cases) else 1


# How much of a long recording to buffer before writing. Bounds both the
# memory held and how much is lost if the process dies mid-run.
CHUNK_S = 300


def _record(args: argparse.Namespace) -> int:
    """Hold the live AIS stream open and append everything heard to the store.

    This is what makes archived runs possible at all: no free API serves
    historical raw Black Sea AIS, so the archive is whatever this system
    recorded while it was running (see :mod:`maritime_sa.sources.ais_store`).
    """

    import time

    from .sources import ais_store, aisstream
    from .sources.base import SourceUnavailable, Window

    seconds = _duration(args.duration)
    # Record in chunks rather than one long listen. A single fetch() holds the
    # whole window in memory and writes once at the end, so `--for 8h` would put
    # nothing on disk for eight hours and lose everything if the process were
    # interrupted. Chunking bounds both the loss window and the memory.
    chunk_s = min(float(CHUNK_S), seconds)
    t_end = time.time() + seconds
    total = 0
    heard = 0
    chunks = 0
    print(f"recording live AIS for {int(seconds)}s in {int(chunk_s)}s chunks ...", flush=True)

    while time.time() < t_end:
        t0 = time.time()
        span = min(chunk_s, t_end - t0)
        if span <= 0:
            break
        try:
            feed, report = aisstream.fetch(Window(t0, t0 + span))
        except SourceUnavailable as exc:
            # A dropped socket or a transient refusal must not end an
            # overnight run; back off briefly and try the next chunk.
            print(f"  chunk failed: {exc}; retrying in 5s", flush=True)
            time.sleep(5)
            continue
        try:
            n = ais_store.record(feed, source="aisstream")
        except OSError as exc:
            print(f"  heard {report.records} records but the store is not writable: {exc}")
            print(f"  ({ais_store.store_dir()} -- set MARITIME_CACHE_DIR to a writable path)")
            return 1
        total += n
        heard += report.records
        chunks += 1
        print(f"  [{chunks:>3}] +{n} rows (total {total}) -- {report.detail}", flush=True)

    print(f"\n  heard {heard} records, wrote {total} rows to {ais_store.store_dir()}")
    print("\n  store coverage (day, rows):")
    for day, count in ais_store.coverage():
        print(f"    {day}  {count:>8}")
    return 0


def _sources(args: argparse.Namespace) -> int:
    """Probe every layer and print what is reachable, without building a scene."""

    bundle = _build_bundle(args) if args.at else _build_live_probe()
    print("\n" + bundle.provenance.render())
    real = [r.layer for r in bundle.provenance.reports if r.ok]
    print(f"\n  real layers: {', '.join(sorted(set(real))) or 'none'}")
    print(f"  degraded   : {', '.join(bundle.provenance.degraded_layers) or 'none'}")
    return 0


def _build_live_probe():
    return build_live_scene(listen_s=5.0)


def _serve(args: argparse.Namespace) -> int:
    import uvicorn

    uvicorn.run("maritime_sa.api:app", host=args.host, port=args.port, reload=args.reload)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="maritime-sa", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("demo", help="run watch mode (seeded by default; --live / --at for real data)")
    d.add_argument("--cards", nargs="*", help="contact ids to print evidence cards for")
    d.add_argument("--card-pdf", metavar="DIR",
                   help="also write each printed card to DIR as a PDF")
    d.add_argument("--json", action="store_true")
    d.add_argument("--live", action="store_true", help="build the scene from live feeds instead")
    d.add_argument("--at", metavar="WHEN",
                   help="build from archived data for a window ending at this ISO-8601 time")
    d.add_argument("--window", default="6h", help="archived window length (default 6h)")
    d.add_argument("--listen", default="120s", help="how long to hold the live AIS stream open")
    d.add_argument("--manifest", metavar="PATH",
                   help="declared-transit JSON (overrides $MARITIME_MANIFEST)")
    d.set_defaults(func=_demo)

    rec = sub.add_parser("record", help="record live AIS into the replay store, for archived runs")
    rec.add_argument("--for", dest="duration", default="15m", help="how long to record (default 15m)")
    rec.set_defaults(func=_record)

    src = sub.add_parser("sources", help="show what each data layer can currently reach")
    src.add_argument("--at", metavar="WHEN", help="probe the archived path for this time instead")
    src.add_argument("--window", default="6h")
    src.set_defaults(func=_sources)

    f = sub.add_parser("forensic", help="build and verify the historical incident package")
    f.add_argument("--export", choices=sorted(EXPORTS), help="also print one export shape")
    f.set_defaults(func=_forensic)

    r = sub.add_parser("retro", help="retro-validation metrics")
    r.add_argument("--json", action="store_true")
    r.add_argument("--month", action="store_true",
                   help="score all 30 days of the synthetic demo month instead of the seeded window")
    r.set_defaults(func=_retro)

    s = sub.add_parser("serve", help="run the FastAPI app")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.add_argument("--reload", action="store_true")
    s.set_defaults(func=_serve)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
