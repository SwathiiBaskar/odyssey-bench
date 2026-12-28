"""Persistent benchmark, leaderboard, report, manifest and replay APIs."""

import csv
import html
import io
import json
import uuid
from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from ..investigator.routes import runtime
from ..long_store import LongStore
from ..evaluation.scenarios import generate
from ..evaluation.schemas import BenchmarkRequest, ReplayRequest, ScenarioRequest
from ..evaluation.store import EvaluationStore, stamp
from .runner import aggregate_run, create_run, registered_agents, start, build_trajectory

router = APIRouter(prefix="/api", tags=["Benchmark and reproducibility"])


@router.get("/benchmark/agents")
def agents():
    st = EvaluationStore()
    rows = list(registered_agents().values())
    for a in rows:
        st.put("agent_registration", a["agent_id"], a, immutable=True)
    return rows


@router.get("/benchmark/scenarios")
def scenarios(split: str | None = None):
    rows = EvaluationStore().list("scenario")
    return [x for x in rows if not split or x["split"] == split]


@router.get("/benchmark/scenarios/{scenario_id}")
def scenario(scenario_id: str):
    row = EvaluationStore().get(scenario_id, "scenario")
    if not row:
        raise HTTPException(404, "Scenario not found")
    return row


@router.post("/benchmark/scenarios/generate")
def create_scenario(req: ScenarioRequest):
    try:
        return generate(req)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/benchmark/scenarios/{scenario_id}/manifest")
def scenario_manifest(scenario_id: str):
    return scenario(scenario_id)


@router.post("/benchmark/runs")
def new_benchmark(req: BenchmarkRequest):
    return create_run(req)


@router.get("/benchmark/runs")
def runs():
    return EvaluationStore().list("benchmark_run")


@router.get("/benchmark/runs/{benchmark_run_id}")
def run(benchmark_run_id: str):
    item = EvaluationStore().get(benchmark_run_id, "benchmark_run")
    if not item:
        raise HTTPException(404, "Benchmark run not found")
    return item


@router.post("/benchmark/runs/{benchmark_run_id}/start")
def start_run(benchmark_run_id: str):
    try:
        return start(benchmark_run_id)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/benchmark/runs/{benchmark_run_id}/resume")
def resume_run(benchmark_run_id: str):
    return start_run(benchmark_run_id)


@router.post("/benchmark/runs/{benchmark_run_id}/cancel")
def cancel_run(benchmark_run_id: str):
    st = EvaluationStore()
    doc = st.get(benchmark_run_id, "benchmark_run")
    if not doc:
        raise HTTPException(404, "Benchmark run not found")
    if doc["status"] not in ("CREATED", "RUNNING", "PAUSED", "PARTIAL"):
        raise HTTPException(409, "Run is already terminal")
    return st.update(
        benchmark_run_id, {"status": "CANCELLED", "cancel_requested": True, "updated_at": stamp()}
    )


@router.get("/benchmark/runs/{benchmark_run_id}/trials")
def trials(benchmark_run_id: str):
    return EvaluationStore().list("benchmark_trial", benchmark_run_id)


@router.get("/benchmark/runs/{benchmark_run_id}/aggregate")
def aggregate(benchmark_run_id: str):
    doc = run(benchmark_run_id)
    if doc.get("aggregate"):
        return doc["aggregate"]
    return aggregate_run(benchmark_run_id)


@router.get("/benchmark/runs/{benchmark_run_id}/comparison")
def comparison(benchmark_run_id: str):
    ts = trials(benchmark_run_id)
    groups = {}
    st = EvaluationStore()
    for t in ts:
        ev = st.get(t.get("evaluation_id"), "evaluation") if t.get("evaluation_id") else None
        if not ev:
            continue
        groups.setdefault(t["agent_id"], []).append(
            {"trial_id": t["trial_id"], "scenario_id": t["scenario_id"], "metrics": ev["metric_results"]}
        )
    return {
        "benchmark_run_id": benchmark_run_id,
        "paired_scenarios": True,
        "agent_count": len(groups),
        "agents": groups,
        "note": "Only actually registered and executed agents appear. A single agent is not presented as a comparison.",
    }


@router.get("/benchmark/leaderboard")
def leaderboard():
    st = EvaluationStore()
    trials_all = st.list("benchmark_trial")
    grouped = {}
    for t in trials_all:
        if not t.get("evaluation_id"):
            continue
        ev = st.get(t["evaluation_id"], "evaluation")
        key = (t["agent_id"], t["agent_version"], t["family"])
        grouped.setdefault(key, []).append(ev)
    rows = []
    for (agent, version, family), evaluations in grouped.items():
        summary = {}
        ids = sorted({m["metric_id"] for ev in evaluations for m in ev["metric_results"]})
        for mid in ids:
            values = [
                m["value"]
                for ev in evaluations
                for m in ev["metric_results"]
                if m["metric_id"] == mid
                and m["status"] == "AVAILABLE"
                and isinstance(m.get("value"), (int, float))
            ]
            summary[mid] = {
                "n": len(values),
                "mean": sum(values) / len(values) if values else None,
                "status": "INSUFFICIENT_SAMPLE" if len(values) < 10 else "AVAILABLE",
            }
        rows.append(
            {
                "agent_id": agent,
                "agent_version": version,
                "scenario_family": family,
                "sample_count": len(evaluations),
                "metrics": summary,
                "ranking": "MULTIDIMENSIONAL; no composite score",
            }
        )
    return {
        "entries": rows,
        "registered_agents": list(registered_agents().values()),
        "note": "No fabricated agents or scores; sample counts are shown per family.",
    }


@router.get("/benchmark/leaderboard/{agent_id}")
def agent_leaderboard(agent_id: str):
    entries = leaderboard()["entries"]
    rows = [x for x in entries if x["agent_id"] == agent_id]
    if not rows and agent_id not in registered_agents():
        raise HTTPException(404, "Agent not found")
    return {"agent_id": agent_id, "entries": rows, "registered": agent_id in registered_agents()}


@router.get("/benchmark/pareto")
def pareto():
    entries = leaderboard()["entries"]
    points = []
    for row in entries:
        accuracy = row["metrics"].get("functional_connectivity_accuracy", {}).get("mean")
        efficiency = row["metrics"].get("investigation_completion", {}).get("mean")
        cost = row["metrics"].get("tool_success_rate", {}).get("mean")
        points.append(
            {
                "agent_id": row["agent_id"],
                "scenario_family": row["scenario_family"],
                "accuracy": accuracy,
                "completion": efficiency,
                "tool_success": cost,
                "pareto_status": "INSUFFICIENT_METRICS"
                if accuracy is None or efficiency is None
                else "CANDIDATE",
            }
        )
    return {
        "dimensions": ["functional_connectivity_accuracy", "investigation_completion", "tool_success_rate"],
        "points": points,
        "note": "Pareto membership is withheld when required metrics are not evaluable.",
    }


@router.get("/runs/{run_id}/manifest")
def manifest(run_id: str):
    item = EvaluationStore().get("manifest-" + run_id, "run_manifest")
    if not item:
        raise HTTPException(404, "Run manifest not found")
    return item


@router.get("/runs/{run_id}/trajectory")
def trajectory(run_id: str):
    item = EvaluationStore().get("trajectory-" + run_id, "action_trajectory")
    if item:
        return item
    rt = runtime()
    research = rt.store.get(run_id)
    if not research:
        raise HTTPException(404, "Run not found")
    return build_trajectory(rt, run_id)


@router.post("/runs/{run_id}/replay")
def replay(run_id: str, req: ReplayRequest):
    st = EvaluationStore()
    mf = st.get("manifest-" + run_id, "run_manifest")
    if not mf:
        raise HTTPException(404, "A persisted benchmark run manifest is required")
    replay_id = "replay-" + uuid.uuid4().hex
    if req.mode == "environment":
        scenario_record = st.get(mf["scenario_id"], "scenario")
        if not scenario_record:
            raise HTTPException(404, "Linked scenario not found")
        try:
            result = LongStore().replay(scenario_record["world_id"])
        except Exception as exc:
            raise HTTPException(422, "Environment replay failed: " + str(exc)) from exc
        body = {
            "replay_id": replay_id,
            "source_run_id": run_id,
            "mode": "environment",
            "status": "COMPLETED" if result.get("matches") else "DIVERGENT",
            "result": result,
            "created_at": stamp(),
        }
        st.put("replay_run", replay_id, body, run_id, immutable=True)
        return body
    rt = runtime()
    source = rt.store.get(run_id)
    if not source:
        raise HTTPException(404, "Source investigation not found")
    new = rt.create(source["objective"])
    rt.launch(new["investigation_id"])
    body = {
        "replay_id": replay_id,
        "source_run_id": run_id,
        "replay_investigation_id": new["investigation_id"],
        "mode": "investigation",
        "status": "RUNNING",
        "created_at": stamp(),
    }
    st.put("replay_run", replay_id, body, run_id)
    return body


@router.get("/runs/{run_id}/replay-results")
def replay_results(run_id: str):
    st = EvaluationStore()
    results = st.list("replay_run", run_id)
    rt = runtime()
    for index, item in enumerate(results):
        if item.get("mode") != "investigation" or item.get("status") != "RUNNING":
            continue
        replay_run = rt.store.get(item["replay_investigation_id"])
        if replay_run and replay_run["status"] in {
            "COMPLETED",
            "COMPLETED_WITH_WARNINGS",
            "BLOCKED",
            "FAILED",
            "CANCELLED",
        }:
            results[index] = st.update(
                item["replay_id"], {"status": replay_run["status"], "updated_at": stamp()}
            )
    return results


@router.get("/runs/{run_id}/reproducibility")
def reproducibility(run_id: str):
    mf = manifest(run_id)
    scenario = EvaluationStore().get(mf["scenario_id"], "scenario")
    return {
        "run_id": run_id,
        "configuration_hash": scenario["configuration_hash"],
        "scenario_identity_hash": scenario["scenario_identity_hash"],
        "action_trajectory_hash": mf["action_trajectory_hash"],
        "initial_state_hash": mf["initial_state_hash"],
        "final_state_hash": mf["final_state_hash"],
        "package_lock_hash": mf["package_lock_hash"],
        "status": "MANIFEST_COMPLETE",
        "limitations": ["Cross-platform bitwise equivalence is not claimed."],
    }


@router.get("/benchmark/reports")
def reports():
    return EvaluationStore().list("benchmark_report")


@router.get("/benchmark/reports/{report_id}")
def report(report_id: str):
    item = EvaluationStore().get(report_id, "benchmark_report")
    if not item:
        raise HTTPException(404, "Benchmark report not found")
    return item


@router.get("/benchmark/reports/{report_id}/export")
def export(report_id: str, format: str = "json"):
    data = report(report_id)
    if format == "json":
        return Response(json.dumps(data, indent=2), media_type="application/json")
    if format == "markdown":
        lines = [
            "# Benchmark report",
            "",
            f"Run: {data['benchmark_run_id']}",
            f"Trials: {data['trial_count']} (completed {data['completed_trials']})",
            "",
            "| Metric | n | Mean | Median | SD |",
            "|---|---:|---:|---:|---:|",
        ]
        lines += [
            f"| {k} | {v['n']} | {v['mean']} | {v['median']} | {v['sd']} |"
            for k, v in data["metrics"].items()
        ]
        return Response("\n".join(lines), media_type="text/markdown")
    if format == "csv":
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["metric", "n", "mean", "median", "sd", "ci95"])
        for key, value in data["metrics"].items():
            w.writerow(
                [key, value["n"], value["mean"], value["median"], value["sd"], json.dumps(value.get("ci95"))]
            )
        return Response(out.getvalue(), media_type="text/csv")
    if format == "html":
        rows = "".join(
            f"<tr><td>{html.escape(k)}</td><td>{v['n']}</td><td>{v['mean']}</td><td>{v['median']}</td></tr>"
            for k, v in data["metrics"].items()
        )
        return Response(
            f"<!doctype html><meta charset=utf-8><h1>Benchmark report</h1><p>{data['trial_count']} trials</p><table><tr><th>Metric</th><th>n</th><th>Mean</th><th>Median</th></tr>{rows}</table>",
            media_type="text/html",
        )
    raise HTTPException(422, "format must be json, markdown, csv, or html")
