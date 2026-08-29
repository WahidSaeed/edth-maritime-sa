"""Command-line entry point: run the whole scenario without a browser.

    python -m maritime_sa.cli demo         # watch queue + evidence cards
    python -m maritime_sa.cli forensic     # build + verify the incident package
    python -m maritime_sa.cli retro        # retro-validation metrics
    python -m maritime_sa.cli serve        # uvicorn on :8000
"""

from __future__ import annotations

import argparse
import json
import sys

from .forensic import EXPORTS
from .pipeline import evidence_card, run_forensic, run_watch
from .retro import run_retro
from .scenario import build_watch_scene, historical_incident


def _demo(args: argparse.Namespace) -> int:
    bundle = build_watch_scene()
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
    report = run_retro()
    print("\n" + report.render())
    if args.json:
        print("\n--- JSON ---")
        print(json.dumps(report.to_dict(), indent=2, default=str))
    return 0 if report.n_pass == len(report.cases) else 1


def _serve(args: argparse.Namespace) -> int:
    import uvicorn

    uvicorn.run("maritime_sa.api:app", host=args.host, port=args.port, reload=args.reload)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="maritime-sa", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("demo", help="run watch mode against the seeded scenario")
    d.add_argument("--cards", nargs="*", help="contact ids to print evidence cards for")
    d.add_argument("--json", action="store_true")
    d.set_defaults(func=_demo)

    f = sub.add_parser("forensic", help="build and verify the historical incident package")
    f.add_argument("--export", choices=sorted(EXPORTS), help="also print one export shape")
    f.set_defaults(func=_forensic)

    r = sub.add_parser("retro", help="retro-validation metrics")
    r.add_argument("--json", action="store_true")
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
