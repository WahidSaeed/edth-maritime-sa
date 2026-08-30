from datetime import datetime, timezone

from trustline.ingest.manifest import Manifest, load_manifest


def test_manifest_loads_and_is_synthetic():
    entries = load_manifest()
    assert entries and all(e.provenance == "synthetic:uspa_public" for e in entries)


def test_active_for_covers_declared_window():
    m = Manifest()
    at = datetime(2026, 7, 19, 20, 0, tzinfo=timezone.utc)
    e = m.active_for(273100001, at)
    assert e is not None and e.direction in ("INBOUND", "OUTBOUND")
    assert m.active_for(273100001, datetime(2020, 1, 1, tzinfo=timezone.utc)) is None


def test_manifested_gap_is_stronger_than_inferred():
    from trustline.config import weights
    manifested = weights().db("GAP_DEFENSIVE_SILENCE_MANIFESTED")
    inferred = weights().db("GAP_DEFENSIVE_SILENCE_INFERRED")
    assert manifested < inferred < 0    # more negative = stronger exculpation
