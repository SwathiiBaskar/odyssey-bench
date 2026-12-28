"""HTTP interface for the durable reference investigator."""

from functools import lru_cache
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from .contracts import Objective, VERSION
from .runtime import Runtime
from . import policy
from .reports import markdown
from .scenarios import scenarios
from ..reference_data import prepare_longitudinal
from .store import uid
from ..models import resolved_data_dir

router = APIRouter(prefix="/api", tags=["Investigator"])


@lru_cache(maxsize=8)
def runtime_for(root):
    return Runtime(root)


def runtime():
    return runtime_for(str(resolved_data_dir()))


def require(rid):
    rt = runtime()
    run = rt.store.get(rid)
    if not run:
        raise HTTPException(404, "Investigation not found")
    return rt, run


def invoke_control(rid, command):
    rt, _ = require(rid)
    try:
        if command in ("start", "resume"):
            return rt.launch(rid, resume=command == "resume")
        return rt.control(rid, command)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/agents")
def agents():
    return [
        {
            "agent_id": "reference-investigator",
            "name": "Reference investigator",
            "version": VERSION,
            "policy_version": policy.POLICY,
            "status": "AVAILABLE",
            "provider": "deterministic",
        }
    ]


@router.get("/agents/{agent_id}")
def agent(agent_id: str):
    if agent_id != "reference-investigator":
        raise HTTPException(404, "Agent not found")
    return agents()[0]


@router.get("/agents/{agent_id}/capabilities")
def agent_capabilities(agent_id: str):
    agent(agent_id)
    return {
        "modalities": ["fMRI", "EEG"],
        "outputs": ["signal", "functional", "effective", "latent", "longitudinal"],
        "permissions": ["OBSERVATION_ACCESS"],
        "tools": [s.describe() for s in runtime().gateway.registry.values()],
    }


@router.get("/investigator/catalog")
def catalog():
    return runtime().gateway.catalog()


@router.get("/investigator/scenarios")
def reference_scenarios():
    return scenarios(runtime().gateway)


@router.post("/research-objectives/validate")
def validate(obj: Objective):
    issues = policy.validate_objective(obj.model_dump(), runtime().gateway.catalog())
    return {"valid": not any(i["severity"] == "error" for i in issues), "issues": issues}


@router.post("/research-objectives")
def create_objective(obj: Objective):
    result = validate(obj)
    if not result["valid"]:
        raise HTTPException(422, result["issues"])
    oid = uid("obj")
    return runtime().store.record(
        oid, "objective", {"objective_id": oid, "objective": obj.model_dump()}, key=oid
    )


@router.get("/research-objectives/{oid}")
def get_objective(oid: str):
    record = runtime().store.record_get(oid)
    if not record or record.get("objective_id") != oid:
        raise HTTPException(404, "Objective not found")
    return record


@router.post("/investigations")
def create_investigation(obj: Objective):
    return runtime().create(obj)


@router.get("/investigations")
def list_investigations():
    return [
        {
            k: r.get(k)
            for k in (
                "investigation_id",
                "objective",
                "status",
                "created_at",
                "updated_at",
                "current_task",
                "budgets",
                "report_id",
                "stop_reason",
                "warnings",
            )
        }
        for r in runtime().store.list()
    ]


@router.get("/investigations/{rid}")
def get_investigation(rid: str):
    _, run = require(rid)
    return {
        k: run.get(k)
        for k in (
            "investigation_id",
            "objective_id",
            "objective",
            "status",
            "created_at",
            "updated_at",
            "current_task",
            "budgets",
            "warnings",
            "stop_reason",
            "report_id",
            "policy_version",
            "findings",
        )
    }


@router.post("/investigations/{rid}/start")
def start(rid: str):
    return invoke_control(rid, "start")


@router.post("/investigations/{rid}/pause")
def pause(rid: str):
    return invoke_control(rid, "pause")


@router.post("/investigations/{rid}/resume")
def resume(rid: str):
    return invoke_control(rid, "resume")


@router.post("/investigations/{rid}/cancel")
def cancel(rid: str):
    return invoke_control(rid, "cancel")


@router.get("/investigations/{rid}/status")
def status(rid: str):
    _, run = require(rid)
    return {
        "status": run["status"],
        "current_task": run["current_task"],
        "budgets": run["budgets"],
        "completed_tasks": sum(t["status"] == "COMPLETED" for t in run["tasks"]),
        "total_tasks": len(run["tasks"]),
        "warnings": run["warnings"],
        "stop_reason": run["stop_reason"],
    }


@router.get("/investigations/{rid}/plan")
def plan(rid: str):
    rt, run = require(rid)
    return {"tasks": run["tasks"], "versions": rt.store.records(rid, "plan")}


@router.get("/investigations/{rid}/tasks")
def tasks(rid: str):
    return require(rid)[1]["tasks"]


def records(rid, kind):
    rt, _ = require(rid)
    return rt.store.records(rid, kind)


@router.get("/investigations/{rid}/decisions")
def decisions(rid: str):
    return records(rid, "decision")


@router.get("/investigations/{rid}/actions")
def actions(rid: str):
    return records(rid, "tool_call")


@router.get("/investigations/{rid}/tool-calls")
def tool_calls(rid: str):
    return records(rid, "tool_call")


@router.get("/investigations/{rid}/timeline")
def timeline(rid: str):
    return records(rid, "event")


@router.get("/investigations/{rid}/memory")
def memory(rid: str):
    rt, _ = require(rid)
    return [fresh(rt, r) for r in rt.store.records(rid, "memory")]


def fresh(rt, record):
    item = dict(record)
    if item.get("source") == "scientific_reasoning" and item.get("reference"):
        from ..reasoning.service import get_set
        try:
            item["status"] = get_set(item["reference"], rt.store.root)["freshness"]["status"]
        except ValueError:
            item["status"] = "STALE"
    oid = item.get("observation_id")
    if oid:
        result = rt.gateway.invoke("get_observation_metadata", {"id": oid})
        if result.status != "SUCCESS" or (
            item.get("source_checksum") and item["source_checksum"] != result.data.get("checksum")
        ):
            item["status"] = "STALE"
    rid = item.get("investigation_id")
    if rid and item.get("analysis_run_id"):
        run = rt.store.get(rid)
        ev = (run or {}).get("evidence", {}).get(item["analysis_run_id"])
        if ev:
            result = rt.gateway.invoke("inspect_evidence", {"id": ev["evidence_id"]})
            if result.status != "SUCCESS" or result.data.get("status") in (
                "STALE",
                "INVALIDATED",
                "SUPERSEDED",
                "WITHDRAWN",
            ):
                item["status"] = "STALE"
    return item


@router.get("/memory/search")
def memory_search(
    participant_id: str | None = None,
    investigation_id: str | None = None,
    session_id: str | None = None,
    limit: int = Query(50, ge=1, le=200),
):
    if not participant_id and not investigation_id:
        return []
    rt = runtime()
    rows = rt.store.records(investigation_id, "memory", participant_id)
    if session_id:
        rows = [r for r in rows if r.get("session_id") == session_id]
    return [fresh(rt, r) for r in rows[-limit:]]


@router.get("/investigations/{rid}/checkpoints")
def checkpoints(rid: str):
    return [{k: v for k, v in r.items() if k != "snapshot"} for r in records(rid, "checkpoint")]


@router.post("/investigations/{rid}/checkpoint")
def checkpoint(rid: str):
    rt, run = require(rid)
    r = rt.store.checkpoint(run)
    return {k: v for k, v in r.items() if k != "snapshot"}


@router.get("/investigations/{rid}/findings")
def findings(rid: str):
    return require(rid)[1]["findings"]


def get_report(rid):
    rt, run = require(rid)
    report = rt.store.record_get(run["report_id"]) if run.get("report_id") else None
    if not report:
        raise HTTPException(404, "Report not available yet")
    return {k: v for k, v in report.items() if k not in ("record_id", "timestamp")}


@router.get("/investigations/{rid}/report")
def report(rid: str):
    return get_report(rid)


@router.get("/investigations/{rid}/report/export")
def export(rid: str, format: str = Query("markdown", pattern="^(markdown|json)$")):
    r = get_report(rid)
    if format == "json":
        import json

        return Response(
            json.dumps(r, indent=2),
            media_type="application/json",
            headers={"Content-Disposition": 'attachment; filename="' + rid + '.json"'},
        )
    return Response(
        markdown(r),
        media_type="text/markdown",
        headers={"Content-Disposition": 'attachment; filename="' + rid + '.md"'},
    )


@router.get("/research-reports")
def reports():
    return [
        {k: v for k, v in r.items() if k not in ("record_id", "timestamp")}
        for r in runtime().store.records(kind="report")
    ]


@router.post("/investigator/scenarios/{scenario_id}/start")
def start_scenario(scenario_id: str):
    rt = runtime()
    if scenario_id == "C":
        prepare_longitudinal(rt.gateway.catalog(), rt.store.root)
    s = scenarios(rt.gateway).get(scenario_id)
    if not s or not s["available"]:
        raise HTTPException(404, "Scenario data unavailable")
    run = rt.create(s["objective"])
    return rt.launch(run["investigation_id"])
