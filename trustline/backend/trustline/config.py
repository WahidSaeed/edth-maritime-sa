"""Config loading + hashing. The evidence_weights hash is bound into every verdict (P5)."""
from __future__ import annotations

import functools
import hashlib
import os
from pathlib import Path
from typing import Any

import yaml


def config_dir() -> Path:
    if v := os.environ.get("TRUSTLINE_CONFIG_DIR"):
        return Path(v)
    return Path(__file__).resolve().parents[2] / "config"


def _load(name: str) -> dict[str, Any]:
    return yaml.safe_load((config_dir() / name).read_text()) or {}


def file_sha256(name: str) -> str:
    return "sha256:" + hashlib.sha256((config_dir() / name).read_bytes()).hexdigest()


@functools.lru_cache(maxsize=1)
def thresholds() -> "Thresholds":
    return Thresholds(_load("thresholds.yaml"))


@functools.lru_cache(maxsize=1)
def weights() -> "Weights":
    return Weights(_load("evidence_weights.yaml"), file_sha256("evidence_weights.yaml"))


@functools.lru_cache(maxsize=1)
def aoi() -> dict[str, Any]:
    return _load("aoi.yaml")


@functools.lru_cache(maxsize=1)
def sources() -> dict[str, Any]:
    return _load("sources.yaml")


def reload() -> None:
    for f in (thresholds, weights, aoi, sources):
        f.cache_clear()


class _Node:
    def __init__(self, raw: Any):
        self._raw = raw

    def __getattr__(self, k: str) -> Any:
        try:
            v = self._raw[k]
        except (KeyError, TypeError) as e:
            raise AttributeError(k) from e
        return _Node(v) if isinstance(v, dict) else v

    def __getitem__(self, k):
        return self._raw[k]

    def get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self._raw
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node


class Thresholds(_Node):
    pass


class Weights:
    def __init__(self, raw: dict[str, Any], sha: str):
        self.sha = sha
        self.version = raw.get("version", "unknown")
        self._db: dict[str, float] = {}
        for group in ("inculpatory", "exculpatory"):
            for k, v in (raw.get(group) or {}).items():
                self._db[k] = float(v)
        self.families: dict[str, dict[str, Any]] = raw.get("families") or {}

    def db(self, key: str) -> float:
        if key not in self._db:
            raise KeyError(f"no weight configured for evidence key {key!r}")
        return self._db[key]

    def family_of(self, key: str) -> str | None:
        for fam, spec in self.families.items():
            if key in spec.get("members", []):
                return fam
        return None

    def family_cap(self, fam: str) -> float:
        return float(self.families[fam]["cap"])
