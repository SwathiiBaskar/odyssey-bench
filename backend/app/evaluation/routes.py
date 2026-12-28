"""Evaluator-only routes. No oracle function is registered with the investigator gateway."""

import csv
import html
import io
import json
from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from .metrics import EVALUATOR_VERSION, METRIC_SCHEMA, evaluate_investigation
from .scenarios import get_truth
from .schemas import EvaluateRequest
from .store import EvaluationStore

router = APIRouter(prefix="/api", tags=["Independent evaluation"])


def metric_definitions():
    return [
        {
            "id": "structural_graph_accuracy",
            "definition": "Structural edge accuracy against sealed synthetic topology.",
            "units": "proportion/weight units",
            "validity": "NOT_EVALUABLE when no compatible structural estimate exists.",
            "source": "SYNTHETIC_ORACLE",
        },
        {
            "id": "functional_connectivity_accuracy",
            "definition": "Estimated functional matrix compared with Pearson dependence recomputed from the same persisted observed signal.",
            "units": "proportion and Pearson r",
            "validity": "Compatible nodes and observation required; not a biological graph truth.",
            "source": "SYNTHETIC_ORACLE or REAL_REFERENCE",
        },
        {
            "id": "effective_connectivity_accuracy",
            "definition": "Directed edge detection and weight error against sealed simulator dynamics.",
            "units": "proportion/weight units",
            "validity": "Compatible directed matrix required.",
            "source": "SYNTHETIC_ORACLE",
        },
        {
            "id": "latent_reconstruction_mae/rmse/correlation",
            "definition": "Point error on aligned finite state samples; no arbitrary alignment is applied.",
            "units": "signal units / Pearson r",
            "validity": "Shape-compatible estimate and sealed latent trajectory required.",
            "source": "SYNTHETIC_ORACLE",
        },
        {
            "id": "hypothesis_identification_f1",
            "definition": "Structured hypothesis labels intersected with sealed scenario labels.",
            "units": "F1",
            "validity": "Requires an explicit compatible structured label; free-text similarity is not scored.",
            "source": "SYNTHETIC_ORACLE",
        },
        {
            "id": "unsupported_claim_rate",
            "definition": "Untraceable finding references plus explicitly causal-overclaim finding statements divided by findings.",
            "units": "proportion",
            "validity": "Operational proxy; does not replace expert scientific review.",
            "source": "REAL_REFERENCE or SYNTHETIC_ORACLE",
        },
        {
            "id": "provenance_completeness",
            "definition": "Findings with an existing analysis and linked observation divided by all findings.",
            "units": "proportion",
            "validity": "No findings yields NOT_EVALUABLE.",
            "source": "REAL_REFERENCE or SYNTHETIC_ORACLE",
        },
        {
            "id": "uncertainty_calibration",
            "definition": "Calibration scores require declared calibrated probabilities and reference labels.",
            "units": "score",
            "validity": "NOT_AVAILABLE for current qualitative predictions.",
            "source": "NOT_AVAILABLE",
        },
        {
            "id": "appropriate_abstention",
            "definition": "Indicator of abstention on a sealed unidentifiable scenario.",
            "units": "proportion",
            "validity": "Requires independent identifiability label.",
            "source": "SYNTHETIC_ORACLE",
        },
        {
            "id": "tool_success_rate",
            "definition": "Successful investigator tool calls divided by recorded tool calls.",
            "units": "proportion",
            "validity": "No calls yields NOT_EVALUABLE.",
            "source": "REAL_REFERENCE",
        },
        {
            "id": "investigation_completion",
            "definition": "Indicator for a completed or completed-with-warnings terminal investigation.",
            "units": "proportion",
            "validity": "One terminal investigation.",
            "source": "REAL_REFERENCE",
        },
        {
            "id": "intervention_execution_reliability",
            "definition": "Completed experiment executions divided by attempted executions.",
            "units": "proportion",
            "validity": "No attempted executions yields NOT_EVALUABLE.",
            "source": "REAL_REFERENCE",
        },
    ]


@router.post("/evaluation/investigations/{investigation_id}")
def evaluate(investigation_id: str, req: EvaluateRequest):
    try:
        return evaluate_investigation(
            investigation_id,
            benchmark_run_id=req.benchmark_run_id,
            agent_id=req.agent_id,
            agent_version=req.agent_version,
        )
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/evaluation/runs")
def evaluation_runs():
    return EvaluationStore().list("evaluation")


@router.get("/evaluation/metrics/definitions")
def definitions():
    return {
        "evaluator_version": EVALUATOR_VERSION,
        "metric_schema_version": METRIC_SCHEMA,
        "metrics": metric_definitions(),
    }


@router.get("/evaluation/runs/{evaluation_id}")
def evaluation(evaluation_id: str):
    item = EvaluationStore().get(evaluation_id, "evaluation")
    if not item:
        raise HTTPException(404, "Evaluation not found")
    return item


@router.get("/evaluation/runs/{evaluation_id}/metrics")
def metrics(evaluation_id: str):
    return evaluation(evaluation_id)["metric_results"]


@router.get("/evaluation/runs/{evaluation_id}/report")
def report(evaluation_id: str):
    item = evaluation(evaluation_id)
    return EvaluationStore().get(item["report_id"], "evaluation_report")


@router.get("/evaluation/runs/{evaluation_id}/truth")
def truth(evaluation_id: str):
    # Truth is disclosed only after the run has been frozen and an evaluator artifact exists.
    item = evaluation(evaluation_id)
    if not item.get("scenario_id"):
        raise HTTPException(404, "No linked synthetic truth")
    try:
        sealed = get_truth(item["scenario_id"])
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    return {
        "scenario_id": sealed["scenario_id"],
        "scenario_family": sealed["evaluation_metadata"]["family"],
        "identifiable": sealed["identifiable"],
        "scenario_hypothesis_labels": sealed["scenario_hypothesis_labels"],
        "known_biological_events": sealed["known_biological_events"],
        "known_acquisition_events": sealed["known_acquisition_events"],
        "control_truth": sealed["control_truth"],
        "truth_artifact_checksums": sealed["truth_artifact_checksums"],
    }


@router.get("/evaluation/investigations/{investigation_id}/provenance")
def provenance(investigation_id: str):
    st = EvaluationStore()
    items = [x for x in st.list("evaluation") if x["investigation_id"] == investigation_id]
    if not items:
        raise HTTPException(404, "No evaluation exists for this investigation")
    return {
        "investigation_id": investigation_id,
        "evaluations": [
            {
                "evaluation_id": x["evaluation_id"],
                "scenario_id": x["scenario_id"],
                "metric_sources": {m["metric_id"]: m["evaluation_source"] for m in x["metric_results"]},
            }
            for x in items
        ],
    }


@router.get("/evaluation/runs/{evaluation_id}/report/export")
def export(evaluation_id: str, format: str = "json"):
    item = evaluation(evaluation_id)
    rows = item["metric_results"]
    if format == "json":
        return Response(json.dumps(item, indent=2), media_type="application/json")
    if format == "markdown":
        lines = [
            f"# Evaluation {evaluation_id}",
            "",
            f"Status: {item['evaluation_status']}",
            "",
            "| Metric | Status | Value | Source |",
            "|---|---|---:|---|",
        ]
        lines += [
            f"| {m['metric_id']} | {m['status']} | {m.get('value')} | {m['evaluation_source']} |"
            for m in rows
        ]
        return Response("\n".join(lines), media_type="text/markdown")
    if format == "csv":
        out = io.StringIO()
        w = csv.DictWriter(
            out,
            fieldnames=[
                "metric_id",
                "status",
                "value",
                "units",
                "evaluation_source",
                "sample_count",
                "formula",
            ],
        )
        w.writeheader()
        w.writerows([{k: m.get(k) for k in w.fieldnames} for m in rows])
        return Response(out.getvalue(), media_type="text/csv")
    if format == "html":
        body = "".join(
            f"<tr><td>{html.escape(m['metric_id'])}</td><td>{m['status']}</td><td>{m.get('value')}</td><td>{m['evaluation_source']}</td></tr>"
            for m in rows
        )
        return Response(
            f"<!doctype html><meta charset=utf-8><title>Evaluation</title><h1>Evaluation {html.escape(evaluation_id)}</h1><p>{item['evaluation_status']}</p><table><tr><th>Metric</th><th>Status</th><th>Value</th><th>Source</th></tr>{body}</table>",
            media_type="text/html",
        )
    raise HTTPException(422, "format must be json, markdown, csv, or html")
