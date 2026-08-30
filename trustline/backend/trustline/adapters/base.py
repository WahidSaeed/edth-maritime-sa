"""Adapter base — every external I/O path has fetch / replay / offline modes (§2.5).

NETWORK_MODE: live | record | offline (default). RECORD_MODE=1 tees fixtures on
every fetch. The backend must serve a full replay demo with NETWORK_MODE=offline
and no outbound connectivity (P6).

Rule: no module outside adapters/ may make an outbound network call. Enforced by
tests/test_boundaries.py.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Iterator


def network_mode() -> str:
    return os.environ.get("NETWORK_MODE", "offline").lower()


def record_mode() -> bool:
    return os.environ.get("RECORD_MODE", "").lower() in ("1", "true", "yes")


def fixtures_dir() -> Path:
    if v := os.environ.get("TRUSTLINE_FIXTURES_DIR"):
        return Path(v)
    return Path(__file__).resolve().parents[3] / "data" / "fixtures"


class OfflineError(RuntimeError):
    pass


class Adapter:
    name: str = "adapter"

    def fixture_path(self, key: str) -> Path:
        return fixtures_dir() / f"{self.name}__{key}.json"

    def load_fixture(self, key: str) -> Any:
        p = self.fixture_path(key)
        if not p.exists():
            raise OfflineError(f"{self.name}: no fixture at {p} (NETWORK_MODE={network_mode()})")
        return json.loads(p.read_text())

    def save_fixture(self, key: str, payload: Any) -> None:
        p = self.fixture_path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(payload, indent=2, default=str))

    def cached_or_fetch(self, key: str, fetch):
        if network_mode() == "offline":
            return self.load_fixture(key)
        payload = fetch()
        if network_mode() == "record" or record_mode():
            self.save_fixture(key, payload)
        return payload


def read_ndjson(path: Path) -> Iterator[dict]:
    with path.open() as fh:
        for line in fh:
            line = line.strip()
            if line:
                yield json.loads(line)
