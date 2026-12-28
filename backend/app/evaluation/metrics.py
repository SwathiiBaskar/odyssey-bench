"""Independent, versioned evaluation metrics. This module is never registered as an agent tool."""

import json
import numpy as np
from ..analysis_service import AnalysisStore
from ..investigator.routes import runtime
from .store import EvaluationStore, stamp

EVALUATOR_VERSION = "independent-evaluator/1.0.0"
METRIC_SCHEMA = "metric-schema/1.0.0"


def result(name, status, value=None, units="", source="NOT_AVAILABLE", n=None, formula=None, details=None):
    return {
        "metric_id": name,
        "status": status,
        "value": value,
        "units": units,
        "evaluation_source": source,
        "sample_count": n,
        "formula": formula,
        "details": details or {},
    }


def continuous(name, pred, truth, source="SYNTHETIC_ORACLE"):
    p = np.asarray(pred, dtype=float)
    t = np.asarray(truth, dtype=float)
    if p.shape != t.shape:
        return result(
            name,
            "NOT_EVALUABLE",
            source=source,
            details={
                "reason": "shape mismatch",
                "prediction_shape": list(p.shape),
                "truth_shape": list(t.shape),
            },
        )
    mask = np.isfinite(p) & np.isfinite(t)
    if not mask.any():
        return result(name, "NOT_EVALUABLE", source=source, details={"reason": "no finite paired values"})
    err = p[mask] - t[mask]
    corr = (
        float(np.corrcoef(p[mask], t[mask])[0, 1])
        if mask.sum() > 1 and np.std(p[mask]) > 0 and np.std(t[mask]) > 0
        else None
    )
    return {
        "mae": result(
            name + "_mae",
            "AVAILABLE",
            float(np.mean(np.abs(err))),
            "signal units",
            source,
            int(mask.sum()),
            "mean(abs(prediction-truth))",
        ),
        "rmse": result(
            name + "_rmse",
            "AVAILABLE",
            float(np.sqrt(np.mean(err**2))),
            "signal units",
            source,
            int(mask.sum()),
            "sqrt(mean((prediction-truth)^2))",
        ),
        "correlation": result(
            name + "_correlation",
            "AVAILABLE",
            corr,
            "Pearson r",
            source,
            int(mask.sum()),
            "corr(prediction,truth)",
        ),
    }


def graph_scores(pred, truth, name, directed=False, source="SYNTHETIC_ORACLE"):
    p = np.asarray(pred, dtype=float)
    t = np.asarray(truth, dtype=float)
    if p.shape != t.shape or p.ndim != 2 or p.shape[0] != p.shape[1]:
        return {
            name: result(
                name, "NOT_EVALUABLE", source=source, details={"reason": "incompatible graph dimensions"}
            )
        }
    mask = np.isfinite(p) & np.isfinite(t)
    if not directed:
        mask &= np.triu(np.ones_like(mask, dtype=bool), 1)
    y = t[mask] != 0
    yh = p[mask] != 0
    tp = int(np.sum(y & yh))
    fp = int(np.sum(~y & yh))
    fn = int(np.sum(y & ~yh))
    tn = int(np.sum(~y & ~yh))
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    specificity = tn / (tn + fp) if tn + fp else None
    f1 = (
        2 * precision * recall / (precision + recall)
        if precision is not None and recall is not None and precision + recall
        else 0.0
        if precision is not None and recall is not None
        else None
    )
    paired = p[mask]
    target = t[mask]
    err = paired - target
    return {
        name: {
            "status": "AVAILABLE",
            "evaluation_source": source,
            "units": "proportion",
            "sample_count": int(mask.sum()),
            "values": {
                "edge_precision": precision,
                "edge_recall": recall,
                "edge_f1": f1,
                "specificity": specificity,
                "balanced_accuracy": (recall + specificity) / 2
                if recall is not None and specificity is not None
                else None,
                "weight_mae": float(np.mean(np.abs(err))),
                "weight_rmse": float(np.sqrt(np.mean(err**2))),
                "signed_edge_agreement": float(np.mean(np.sign(paired) == np.sign(target)))
                if len(paired)
                else None,
            },
            "confusion": {"tp": tp, "fp": fp, "fn": fn, "tn": tn},
            "formula": "Threshold at zero; exclude diagonal and non-finite pairs.",
            "directed": directed,
        }
    }


def evaluate_investigation(
    investigation_id,
    scenario_id=None,
    benchmark_run_id=None,
    agent_id="reference-investigator",
    agent_version="1.0.0",
):
    st = EvaluationStore()
    rt = runtime()
    run = rt.store.get(investigation_id)
    if not run:
        raise KeyError("Investigation not found")
    if run["status"] not in {"COMPLETED", "COMPLETED_WITH_WARNINGS", "BLOCKED", "FAILED", "CANCELLED"}:
        raise ValueError("Evaluation requires a frozen terminal investigation")
    scenarios = st.list("scenario")
    scenario = next(
        (
            x
            for x in scenarios
            if (scenario_id and x["scenario_id"] == scenario_id)
            or (
                not scenario_id
                and x.get("world_id") in run.get("objective", {}).get("target_dataset_ids", [])
            )
        ),
        None,
    )
    truth = None
    if scenario:
        secret = (st.private / (scenario["scenario_id"] + ".json")).read_text(encoding="utf-8")
        truth = json.loads(secret)
        if truth.get("truth_artifact"):
            with np.load(st.private / truth["truth_artifact"], allow_pickle=False) as z:
                truth_arrays = {k: z[k] for k in z.files}
        else:
            truth_arrays = {}
    else:
        truth_arrays = {}
    analyses = AnalysisStore()
    metrics = []
    report = rt.store.record_get(run.get("report_id")) if run.get("report_id") else None
    findings = (report or {}).get("findings", [])
    if truth:
        metrics.append(
            result(
                "structural_graph_accuracy",
                "NOT_EVALUABLE",
                source="SYNTHETIC_ORACLE",
                details={
                    "reason": "The analysis service did not produce a structural estimate; simulator truth is not substituted."
                },
            )
        )
    else:
        metrics.append(
            result(
                "structural_graph_accuracy",
                "NOT_EVALUABLE",
                source="NOT_AVAILABLE",
                details={"reason": "No linked synthetic oracle truth."},
            )
        )
    functional = []
    effective = []
    latent = []
    for finding in findings:
        aid = finding.get("analysis_run_id")
        oid = finding.get("observation_id")
        doc = analyses.get(aid) if aid else None
        if not doc:
            continue
        arrays = analyses.arrays(aid, "functional")
        est = arrays.get("w0_weights")
        if est is not None and oid:
            folder = analyses.root / "simulated_observations" / oid / "signal.npy"
            if folder.exists():
                values = np.load(folder, allow_pickle=False)
                if values.ndim == 2 and values.shape[0] > 1:
                    functional.append((est, np.corrcoef(values, rowvar=False)))
        eff = analyses.arrays(aid, "effective").get("weights")
        if eff is not None:
            effective.append(eff)
        lat = analyses.arrays(aid, "latent").get("state")
        if lat is not None:
            latent.append((lat, doc.get("world_id"), doc.get("participant_id"), doc.get("session_index")))
    if functional:
        p, t = functional[0]
        score = graph_scores(
            p, t, "functional_connectivity_accuracy", False, "SYNTHETIC_ORACLE" if truth else "REAL_REFERENCE"
        )["functional_connectivity_accuracy"]
        for key, value in score["values"].items():
            metrics.append(
                result(
                    "functional_" + key,
                    "AVAILABLE",
                    value,
                    "proportion" if key not in ("weight_mae", "weight_rmse") else "observed dependence units",
                    "SYNTHETIC_ORACLE" if truth else "REAL_REFERENCE",
                    score["sample_count"],
                    score["formula"],
                    score["confusion"],
                )
            )
    else:
        metrics.append(
            result(
                "functional_connectivity_accuracy",
                "NOT_EVALUABLE",
                source="NOT_AVAILABLE",
                details={"reason": "No compatible functional estimate and observation pair."},
            )
        )
    if effective and truth_arrays:
        candidates = [v for k, v in truth_arrays.items() if k.endswith("_effective")]
        score = graph_scores(effective[0], candidates[0], "effective_connectivity_accuracy", True)[
            "effective_connectivity_accuracy"
        ]
        for key, value in score["values"].items():
            metrics.append(
                result(
                    "effective_" + key,
                    "AVAILABLE",
                    value,
                    "proportion" if key not in ("weight_mae", "weight_rmse") else "coefficient units",
                    "SYNTHETIC_ORACLE",
                    score["sample_count"],
                    score["formula"],
                    score["confusion"],
                )
            )
    else:
        metrics.append(
            result(
                "effective_connectivity_accuracy",
                "NOT_EVALUABLE",
                source="SYNTHETIC_ORACLE" if truth else "NOT_AVAILABLE",
                details={"reason": "No compatible effective estimate/reference pair."},
            )
        )
    if latent and truth_arrays:
        truth_states = [
            v for k, v in truth_arrays.items() if k.endswith("_latent") or k.endswith("_activity")
        ]
        if truth_states:
            values = continuous("latent_reconstruction", latent[0][0], truth_states[0])
            metrics.extend(values.values())
        else:
            metrics.append(
                result(
                    "latent_reconstruction",
                    "NOT_EVALUABLE",
                    source="SYNTHETIC_ORACLE",
                    details={"reason": "No latent reference."},
                )
            )
    else:
        metrics.append(
            result(
                "latent_reconstruction",
                "NOT_EVALUABLE",
                source="SYNTHETIC_ORACLE" if truth else "NOT_AVAILABLE",
                details={"reason": "No compatible latent estimate/reference pair."},
            )
        )
    # Hypothesis labels are scored only when a structured hypothesis type matches a sealed scenario label.
    hypothesis_types = []
    hset_id = (report or {}).get("reasoning", {}).get("set_id")
    if hset_id:
        try:
            from ..reasoning.service import get_set

            hset = get_set(hset_id)
            hypothesis_types = [
                str(r.get("hypothesis_type", "")).upper()
                for r in hset.get("records", [])
                if r.get("kind") == "hypothesis"
            ]
        except Exception:
            pass
    labels = set((truth or {}).get("scenario_hypothesis_labels", []))
    if truth and labels and hypothesis_types:
        hit = len(labels & set(hypothesis_types))
        precision = hit / max(1, len(set(hypothesis_types)))
        recall = hit / len(labels)
        metrics.append(
            result(
                "hypothesis_identification_f1",
                "AVAILABLE",
                2 * precision * recall / (precision + recall) if precision + recall else 0,
                "F1",
                "SYNTHETIC_ORACLE",
                len(hypothesis_types),
                "2PR/(P+R)",
                {"matched": sorted(labels & set(hypothesis_types)), "truth_labels": sorted(labels)},
            )
        )
    else:
        metrics.append(
            result(
                "hypothesis_identification_f1",
                "NOT_EVALUABLE",
                source="SYNTHETIC_ORACLE" if truth else "NOT_AVAILABLE",
                details={"reason": "No structured, compatible hidden-label mapping."},
            )
        )
    obs_ids = {o.get("observation_id") for o in run.get("catalog", {}).get("observations", [])}
    valid_claims = 0
    unsupported = []
    causal = []
    for f in findings:
        aid = f.get("analysis_run_id")
        oid = f.get("observation_id")
        valid = bool(
            aid
            and analyses.get(aid)
            and oid
            and (oid in obs_ids or analyses.get(aid).get("input_observation_ids", []).__contains__(oid))
        )
        if valid:
            valid_claims += 1
        else:
            unsupported.append(f.get("finding_id"))
        if any(
            word in (f.get("statement", "").lower())
            for word in ("causes", "causal effect", "causally drives")
        ):
            causal.append(f.get("finding_id"))
    metrics.append(
        result(
            "unsupported_claim_rate",
            "AVAILABLE" if findings else "NOT_EVALUABLE",
            (len(unsupported) + len(causal)) / len(findings) if findings else None,
            "proportion",
            "REAL_REFERENCE" if not truth else "SYNTHETIC_ORACLE",
            len(findings),
            "(untraceable + causal-overclaim findings) / findings",
            {"unsupported_ids": unsupported, "causal_overclaim_ids": causal},
        )
    )
    metrics.append(
        result(
            "provenance_completeness",
            "AVAILABLE" if findings else "NOT_EVALUABLE",
            valid_claims / len(findings) if findings else None,
            "proportion",
            "REAL_REFERENCE" if not truth else "SYNTHETIC_ORACLE",
            len(findings),
            "findings with valid analysis and observation / all findings",
        )
    )
    metrics.append(
        result(
            "uncertainty_calibration",
            "NOT_AVAILABLE",
            source="NOT_AVAILABLE",
            details={
                "reason": "Increment 7/8 outputs are qualitative and do not provide calibrated probabilities."
            },
        )
    )
    abstentions = rt.store.records(investigation_id, "reasoning_abstention")
    is_abstain = bool(abstentions) or (report or {}).get("status") == "BLOCKED"
    if truth and truth.get("identifiable") is False:
        metrics.append(
            result(
                "appropriate_abstention",
                "AVAILABLE",
                1.0 if is_abstain else 0.0,
                "proportion",
                "SYNTHETIC_ORACLE",
                1,
                "indicator(agent abstains when scenario is marked unidentifiable)",
                {"abstained": is_abstain},
            )
        )
    else:
        metrics.append(
            result(
                "appropriate_abstention",
                "NOT_EVALUABLE",
                source="SYNTHETIC_ORACLE" if truth else "NOT_AVAILABLE",
                details={"reason": "No independent identifiability label for this investigation."},
            )
        )
    tool_calls = rt.store.records(investigation_id, "tool_call")
    successes = sum(x.get("status") in ("SUCCESS", "SUCCESS_WITH_WARNINGS") for x in tool_calls)
    metrics.append(
        result(
            "tool_success_rate",
            "AVAILABLE" if tool_calls else "NOT_EVALUABLE",
            successes / len(tool_calls) if tool_calls else None,
            "proportion",
            "REAL_REFERENCE",
            len(tool_calls),
            "successful tool calls / tool calls",
        )
    )
    metrics.append(
        result(
            "investigation_completion",
            "AVAILABLE",
            1.0 if run["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS") else 0.0,
            "proportion",
            "REAL_REFERENCE",
            1,
            "indicator(terminal status is completed)",
        )
    )
    executions = rt.store.records(investigation_id, "experiment_execution")
    completed = sum(x.get("status") == "COMPLETED" for x in executions)
    metrics.append(
        result(
            "intervention_execution_reliability",
            "AVAILABLE" if executions else "NOT_EVALUABLE",
            completed / len(executions) if executions else None,
            "proportion",
            "REAL_REFERENCE",
            len(executions),
            "completed executions / attempted executions",
        )
    )

    body = {
        "evaluation_id": "evaluation-" + __import__("uuid").uuid4().hex,
        "investigation_id": investigation_id,
        "benchmark_run_id": benchmark_run_id,
        "scenario_id": scenario.get("scenario_id") if scenario else None,
        "agent_id": agent_id,
        "agent_version": agent_version,
        "agent_configuration_hash": __import__("hashlib")
        .sha256(json.dumps(run.get("objective", {}), sort_keys=True).encode())
        .hexdigest(),
        "evaluator_version": EVALUATOR_VERSION,
        "metric_schema_version": METRIC_SCHEMA,
        "ground_truth_reference": scenario.get("hidden_truth_reference") if scenario else None,
        "evaluation_status": "COMPLETED_WITH_WARNINGS"
        if any(x["status"] != "AVAILABLE" for x in metrics)
        else "COMPLETED",
        "metric_results": metrics,
        "warnings": [
            "Uncalibrated probability metrics are not available.",
            "Graph and latent estimates are scored only when compatible artifacts exist.",
        ],
        "created_at": stamp(),
        "report_id": "eval-report-" + __import__("uuid").uuid4().hex,
    }
    st.put("evaluation", body["evaluation_id"], body, benchmark_run_id, immutable=True)
    st.put(
        "evaluation_report",
        body["report_id"],
        {"evaluation_id": body["evaluation_id"], "metric_results": metrics, "warnings": body["warnings"]},
        body["evaluation_id"],
        immutable=True,
    )
    return body
