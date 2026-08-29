from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .domain import AisContext, EoDetection, RfEvent, ScenarioManifest
from .geometry import CameraCalibration


class FixtureError(ValueError):
    """Stable, redacted error for invalid or unavailable scenario inputs."""


@dataclass(frozen=True, slots=True)
class ScenarioData:
    manifest: ScenarioManifest
    rf_events: tuple[RfEvent, ...]
    eo_detections: tuple[EoDetection, ...]
    ais_context: AisContext | None
    calibration: CameraCalibration
    rules: dict[str, Any]
    replay_output: dict[str, Any]
    root: Path


def _fail(code: str) -> None:
    raise FixtureError(code)


def _safe_path(root: Path, relative: str) -> Path:
    rel = Path(relative)
    if rel.is_absolute() or ".." in rel.parts:
        _fail("PATH_OUTSIDE_ROOT")
    unresolved = root / rel
    if unresolved.is_symlink():
        _fail("SYMLINK_NOT_ALLOWED")
    candidate = unresolved.resolve()
    try:
        candidate.relative_to(root.resolve())
    except ValueError:
        _fail("PATH_OUTSIDE_ROOT")
    return candidate


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        _fail("FILE_READ_FAILED")


def _sha256(path: Path) -> str:
    try:
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        _fail("FILE_READ_FAILED")


def _check_ref(root: Path, relative: str, expected: str) -> Path:
    path = _safe_path(root, relative)
    if not path.is_file():
        _fail("MISSING_FILE")
    if _sha256(path) != expected:
        _fail("HASH_MISMATCH")
    return path


def load_scenario(fixtures_root: Path, scenario_id: str) -> ScenarioData:
    if not re.fullmatch(r"[a-z][a-z0-9-]{2,63}", scenario_id):
        _fail("SCENARIO_NOT_FOUND")
    root = fixtures_root.resolve() / scenario_id
    if not root.is_dir() or root.is_symlink():
        _fail("SCENARIO_NOT_FOUND")
    manifest_path = root / "manifest.json"
    if not manifest_path.is_file() or manifest_path.is_symlink():
        _fail("MISSING_FILE")
    raw = _read_json(manifest_path)
    try:
        manifest = ScenarioManifest.model_validate(raw)
    except Exception as exc:
        raise FixtureError("SCHEMA_INVALID") from exc
    if manifest.scenario_id != scenario_id:
        _fail("SCENARIO_NOT_FOUND")

    rf_path = _check_ref(root, manifest.rf_events.relative_path, manifest.rf_events.sha256)
    eo_path = _check_ref(root, manifest.eo_media.relative_path, manifest.eo_media.sha256)
    calibration_path = _check_ref(root, manifest.camera_calibration.relative_path, manifest.camera_calibration.sha256)
    rules_path = _check_ref(root, manifest.rules.relative_path, manifest.rules.sha256)
    model_path = _check_ref(root, manifest.optical_model.relative_path, manifest.optical_model.artifact_sha256)
    replay_output = _read_json(model_path)
    if not isinstance(replay_output, dict):
        _fail("SCHEMA_INVALID")
    if manifest.ais_context is not None:
        ais_path = _check_ref(root, manifest.ais_context.relative_path, manifest.ais_context.sha256)
        ais_raw = _read_json(ais_path)
        try:
            ais_context = AisContext.model_validate(ais_raw)
        except Exception as exc:
            raise FixtureError("SCHEMA_INVALID") from exc
    else:
        ais_context = None
    try:
        rf_events = tuple(RfEvent.model_validate(item) for item in _read_json(rf_path))
        eo_detections = tuple(EoDetection.model_validate(item) for item in _read_json(eo_path))
        calibration = CameraCalibration.model_validate(_read_json(calibration_path))
        rules = _read_json(rules_path)
        if not isinstance(rules, dict):
            _fail("SCHEMA_INVALID")
    except FixtureError:
        raise
    except Exception as exc:
        raise FixtureError("SCHEMA_INVALID") from exc
    if not rf_events or not eo_detections:
        _fail("SCHEMA_INVALID")
    if _sha256(model_path) != manifest.optical_model.artifact_sha256:
        _fail("HASH_MISMATCH")
    return ScenarioData(manifest, rf_events, eo_detections, ais_context, calibration, rules, replay_output, root)
