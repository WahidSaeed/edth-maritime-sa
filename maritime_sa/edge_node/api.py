from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field

from .application import EdgeNodeService, RunSnapshot
from .domain import DecisionAction
from .fixtures import FixtureError


router = APIRouter(tags=["RF/EO edge node"])
_EDGE_SERVICE: EdgeNodeService | None = None


class ScenarioRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario_id: str = Field(pattern=r"^[a-z][a-z0-9-]{2,63}$")


class WaterlineRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    waterline_pixel: tuple[int, int] | None = None
    confirmation: Literal["OPERATOR_CONFIRMED", "OPERATOR_MOVED", "OPERATOR_REJECTED"]


class DecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: DecisionAction
    rationale: str = Field(min_length=1, max_length=500)


def _service() -> EdgeNodeService:
    global _EDGE_SERVICE
    if _EDGE_SERVICE is None:
        fixture_root = Path(os.environ.get("MARITIME_EDGE_FIXTURES", "fixtures"))
        db_path = Path(os.environ.get("MARITIME_EDGE_DB", "var/edge-node.sqlite3"))
        _EDGE_SERVICE = EdgeNodeService(fixtures_root=fixture_root, db_path=db_path)
    return _EDGE_SERVICE


def _error(exc: ValueError) -> HTTPException:
    code = str(exc)
    if code == "RUN_NOT_FOUND":
        return HTTPException(status_code=404, detail={"code": code})
    if code in {"WAITING_FOR_CONFIRMATION", "WAITING_FOR_DECISION"}:
        return HTTPException(status_code=409, detail={"code": code})
    if code in {"EVIDENCE_NOT_READY", "INCOMPLETE_ASSESSMENT"}:
        return HTTPException(status_code=422, detail={"code": code})
    return HTTPException(status_code=422, detail={"code": "INVALID_REQUEST"})


def _public_error(exc: HTTPException) -> HTTPException:
    detail = exc.detail if isinstance(exc.detail, dict) else {"code": "REQUEST_FAILED"}
    return HTTPException(status_code=exc.status_code, detail=detail)


def _payload(snapshot: RunSnapshot) -> dict:
    return snapshot.model_dump(mode="json")


@router.get("/scenarios")
def scenarios() -> dict:
    return {"scenarios": [manifest.model_dump(mode="json") for manifest in _service().list_scenarios()]}


@router.post("/runs", status_code=status.HTTP_201_CREATED)
def create_run(request: ScenarioRequest) -> dict:
    try:
        return _payload(_service().create_run(request.scenario_id))
    except FixtureError as exc:
        raise HTTPException(status_code=422, detail={"code": str(exc)}) from exc


@router.get("/runs/{run_id}")
def get_run(run_id: str) -> dict:
    try:
        return _payload(_service().get_run(run_id))
    except ValueError as exc:
        raise _public_error(_error(exc)) from exc


@router.post("/runs/{run_id}/waterline")
def submit_waterline(run_id: str, request: WaterlineRequest) -> dict:
    try:
        return _payload(_service().submit_waterline(run_id, request.waterline_pixel, request.confirmation))
    except FixtureError as exc:
        raise HTTPException(status_code=422, detail={"code": str(exc)}) from exc
    except ValueError as exc:
        raise _public_error(_error(exc)) from exc


@router.post("/runs/{run_id}/decision")
def record_decision(run_id: str, request: DecisionRequest) -> dict:
    try:
        return _payload(_service().record_decision(run_id, request.action, request.rationale))
    except FixtureError as exc:
        raise HTTPException(status_code=422, detail={"code": str(exc)}) from exc
    except ValueError as exc:
        raise _public_error(_error(exc)) from exc


@router.get("/runs/{run_id}/alert")
def get_alert(run_id: str) -> dict:
    try:
        snapshot = _service().get_run(run_id)
    except ValueError as exc:
        raise _public_error(_error(exc)) from exc
    if snapshot.alert is None:
        raise HTTPException(status_code=404, detail={"code": "ALERT_NOT_FOUND"})
    return snapshot.alert.model_dump(mode="json")


@router.get("/runs/{run_id}/evidence")
def get_evidence(run_id: str) -> dict:
    try:
        snapshot = _service().get_run(run_id)
    except ValueError as exc:
        raise _public_error(_error(exc)) from exc
    if snapshot.evidence is None:
        raise HTTPException(status_code=404, detail={"code": "EVIDENCE_NOT_READY"})
    return snapshot.evidence.model_dump(mode="json")


@router.post("/runs/{run_id}/verify")
def verify_evidence(run_id: str) -> dict:
    try:
        return _service().verify_evidence(run_id).model_dump(mode="json")
    except FixtureError as exc:
        raise HTTPException(status_code=422, detail={"code": str(exc)}) from exc
    except ValueError as exc:
        raise _public_error(_error(exc)) from exc
