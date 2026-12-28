"""Persistent, budget-aware experiment planning on the existing simulator.

Predictions use qualitative hypothesis-conditioned signatures. Because Increment 7
does not provide calibrated priors and experiment likelihoods, the service reports
an explicit discrimination index and does not label it Bayesian EIG.
"""

import hashlib
import json
import threading
from datetime import datetime, timezone

import numpy as np

from .active_contracts import CandidateRequest
from .atlas import regions
from .evidence_repository import Graph, stable
from .evidence_schema import N, EvidenceInput, Relation
from .evidence_knowledge import register_evidence
from .analysis_models import AnalysisConfig, AnalysisRequest
from .analysis_service import AnalysisStore, run_analysis
from .reasoning.service import generate as generate_reasoning
from .investigator.routes import runtime
from .investigator.store import uid
from .long_models import InterventionRequest
from .long_routes import LongStore, run_intervention
from .reasoning.service import get_set
from .evidence_provenance import sync as sync_evidence

POLICY = "active-investigation/1.0"
LOCK = threading.RLock()


def stamp():
    return datetime.now(timezone.utc).isoformat()


def record(rid, kind, body, key=None):
    return runtime().store.record(rid, kind, body, scope=rid, key=key)


def records(rid, kind=None):
    return runtime().store.records(rid, kind)


def get_record(rid, key):
    item = runtime().store.record_get(key)
    if not item:
        item = next(
            (record for record in records(rid) if record.get("experiment_candidate_id") == key),
            None,
        )
    if not item or item.get("investigation_id") != rid:
        raise KeyError("Experiment record not found")
    return item


def hypothesis_records(hset):
    return [r for r in hset["records"] if r["kind"] == "hypothesis"]


def source_world(hset):
    for item in hset.get("scope", []):
        wid = item.get("world_id")
        if wid and LongStore().get_doc("long_worlds", wid):
            return wid
    worlds = LongStore().all_docs("long_worlds")
    return worlds[0]["world_id"] if worlds else None


def budget_state(rid):
    setups = records(rid, "active_budget")
    if not setups:
        return None
    setup = setups[-1]["allocation"]
    ledger = records(rid, "budget_ledger")
    spent = {key: 0.0 for key in setup if key != "maximum_experiments" and key != "minimum_discrimination"}
    reserved = {key: 0.0 for key in spent}
    for entry in ledger:
        if entry["state"] == "RESERVED":
            for key, value in entry["amounts"].items():
                reserved[key] += value
        elif entry["state"] == "COMMITTED":
            for key, value in entry["actual"].items():
                spent[key] += value
    return {
        "allocation": setup,
        "spent": spent,
        "reserved": reserved,
        "remaining": {k: setup[k] - spent[k] - reserved[k] for k in spent},
        "ledger": ledger,
    }


def init_budget(rid, config):
    if not records(rid, "active_budget"):
        record(rid, "active_budget", {"allocation": config.model_dump(), "policy": POLICY})
    return budget_state(rid)


def hypothesis_signature(h, experiment_type, control):
    kind = (h.get("hypothesis_type") or "").upper()
    if experiment_type == "MATCHED_INTERVENTION":
        if "BIOLOGICAL" in kind or "DIRECTIONAL" in kind:
            return "target_response_with_directional_effect"
        if "ACQUISITION" in kind or "QUALITY" in kind:
            return "response_sensitive_to_measurement_or_quality"
        return "response_indeterminate_under_unmeasured_input"
    if "BIOLOGICAL" in kind or "DIRECTIONAL" in kind:
        return "relationship_persists_under_repeat"
    if "ACQUISITION" in kind:
        return "relationship_changes_with_configuration"
    if "QUALITY" in kind:
        return "relationship_tracks_quality_metrics"
    return "repeat_may_remain_ambiguous"


def discrimination(predictions):
    signatures = [p["predicted_outcome"]["signature"] for p in predictions]
    n = len(signatures)
    if n < 2:
        return {
            "metric": "heuristic_discrimination_index",
            "value": 0.0,
            "range": [0, 1],
            "status": "INSUFFICIENT_COMPETING_HYPOTHESES",
            "explanation": "At least two competing hypotheses with predictions are required.",
        }
    pairs = [(a, b) for i, a in enumerate(signatures) for b in signatures[i + 1 :]]
    value = sum(a != b for a, b in pairs) / len(pairs)
    return {
        "metric": "heuristic_discrimination_index",
        "value": round(value, 6),
        "range": [0, 1],
        "status": "QUALITATIVE_PREDICTIONS",
        "pairs": len(pairs),
        "distinct_signatures": len(set(signatures)),
        "explanation": "Fraction of hypothesis pairs with different qualitative outcome signatures. Not Bayesian EIG.",
    }


def feasibility(world, experiment_type, budget, cost, region_ids):
    if not world:
        return {"status": "NOT_SUPPORTED", "reasons": ["No synthetic longitudinal world is available"]}
    config = world["config"]
    valid_regions = {r.region_id for r in regions()[: config["regions"]]}
    if not set(region_ids) <= valid_regions:
        return {
            "status": "TARGET_UNAVAILABLE",
            "reasons": ["One or more target regions are outside the world atlas"],
        }
    if config["participants"] < 1:
        return {"status": "TARGET_UNAVAILABLE", "reasons": ["No available synthetic participants"]}
    if (
        experiment_type == "SIMULATED_ACQUISITION"
        and world["clock"] >= config["sessions"] * config["time_steps"]
    ):
        return {"status": "INFEASIBLE", "reasons": ["The configured session schedule is complete"]}
    if cost["experiment"] > budget["experiment"] or cost["acquisition"] > budget["acquisition"]:
        return {
            "status": "BUDGET_EXCEEDED",
            "reasons": ["Allocated experiment or acquisition resources are insufficient"],
        }
    return {
        "status": "FEASIBLE",
        "reasons": [],
        "participant": f"{world['world_id']}-p01",
        "modality": "fMRI",
        "regions": region_ids,
        "origin": "SYNTHETIC",
        "tool": "existing longitudinal simulator",
    }


def generate(rid, request: CandidateRequest):
    run = runtime().store.get(rid)
    if not run:
        raise KeyError("Investigation not found")
    hset = get_set(request.hypothesis_set_id)
    if hset["investigation_id"] != rid:
        raise ValueError("Hypothesis set does not belong to this investigation")
    world_id = request.world_id or source_world(hset)
    world = LongStore().get_doc("long_worlds", world_id) if world_id else None
    allocation = init_budget(rid, request.budget)
    hypotheses = hypothesis_records(hset)
    if not hypotheses:
        raise ValueError("The hypothesis set contains no competing hypotheses")
    available_regions = [r.region_id for r in regions()[: world["config"]["regions"] if world else 2]]
    requested_pair = next(
        (
            h.get("pair")
            for h in hypotheses
            if len(h.get("pair", [])) >= 2 and set(h["pair"]) <= set(available_regions)
        ),
        None,
    )
    regions_list = list(requested_pair[:2]) if requested_pair else available_regions[:2]
    candidate_specs = []
    if request.include_acquisition:
        candidate_specs.append(
            (
                "SIMULATED_ACQUISITION",
                "Repeat a scheduled synthetic fMRI observation",
                {"experiment": 4, "acquisition": 4, "processing": 2, "storage": 1, "tools": 1},
                "baseline",
            )
        )
    if request.include_intervention:
        candidate_specs.append(
            (
                "MATCHED_INTERVENTION",
                "Compare a bounded synthetic regional intervention with its matched control",
                {"experiment": 8, "acquisition": 3, "processing": 2, "storage": 1, "tools": 2},
                "sham",
            )
        )
        if len(available_regions) > 1:
            candidate_specs.append(
                (
                    "MATCHED_INTERVENTION",
                    "Compare a target intervention with a distinct non-target control",
                    {"experiment": 10, "acquisition": 4, "processing": 3, "storage": 2, "tools": 3},
                    "non_target",
                )
            )
    candidates = []
    for typ, question, cost, control in candidate_specs:
        predictions = [
            {
                "prediction_id": uid("pred"),
                "hypothesis_id": h["id"],
                "hypothesis_version_id": h["version"],
                "prediction_model": "qualitative-signature/1.0",
                "predicted_variable": "target_region_mean_response",
                "predicted_direction": "conditional",
                "predicted_outcome": {
                    "signature": hypothesis_signature(h, typ, control),
                    "description": hypothesis_signature(h, typ, control).replace("_", " "),
                },
                "uncertainty": "Qualitative; no calibrated outcome likelihood available",
                "assumptions": ["Synthetic fMRI region-level measurement", "Matched branch initial state"],
            }
            for h in hypotheses
        ]
        info = discrimination(predictions)
        risk = {
            "index": 0.1 if typ == "SIMULATED_ACQUISITION" else 0.2,
            "factors": ["Synthetic-only execution", "Possible unavailable or low-quality measurement"],
            "clinical_risk": "NONE; no human intervention",
        }
        feas = feasibility(world, typ, allocation["remaining"], cost, regions_list)
        utility = {
            "discrimination_value": info["value"],
            "experiment_cost": cost["experiment"],
            "risk_index": risk["index"],
            "lambda_cost": 0.02,
            "mu_risk": 0.1,
            "value": round(info["value"] - 0.02 * cost["experiment"] - 0.1 * risk["index"], 6),
        }
        candidate = {
            "experiment_candidate_id": uid("candidate"),
            "investigation_id": rid,
            "hypothesis_set_id": request.hypothesis_set_id,
            "target_hypothesis_ids": [h["id"] for h in hypotheses],
            "research_question": question,
            "experiment_type": typ,
            "target_participants": [feas.get("participant")] if feas.get("participant") else [],
            "target_sessions": [],
            "target_regions": regions_list,
            "target_channels": [],
            "selected_modality": "fMRI",
            "world_id": world_id,
            "acquisition_configuration": {"modality": "fMRI", "configuration": "existing simulator schedule"}
            if typ == "SIMULATED_ACQUISITION"
            else {},
            "intervention_configuration": {
                "mechanism": "input",
                "magnitude": 0.2,
                "duration": 8,
                "persistent": False,
            }
            if typ == "MATCHED_INTERVENTION"
            else {},
            "control_configuration": {"type": control},
            "required_resources": cost,
            "estimated_cost": cost,
            "risk_assessment": risk,
            "feasibility": feas,
            "feasibility_status": feas["status"],
            "predicted_outcomes": predictions,
            "expected_information_value": {
                "bayesian_eig": None,
                "units": None,
                "reason": "No calibrated priors and likelihood model in the current hypothesis records",
                "heuristic": info,
            },
            "decision_utility": utility,
            "selection_status": "CANDIDATE",
            "rationale": question,
            "origin": "SYNTHETIC",
            "policy_version": POLICY,
            "created_at": stamp(),
        }
        candidate["experiment_signature"] = hashlib.sha256(
            json.dumps(
                [world_id, typ, control, candidate["target_participants"], regions_list],
                separators=(",", ":"),
            ).encode()
        ).hexdigest()
        completed_signatures = {
            x.get("experiment_signature")
            for x in records(rid, "experiment_execution")
            if x.get("status") == "COMPLETED"
        }
        if candidate["experiment_signature"] in completed_signatures:
            candidate["feasibility_status"] = "INFEASIBLE"
            candidate["feasibility"] = {
                "status": "INFEASIBLE",
                "reasons": ["Equivalent experiment already completed"],
            }
            candidate["selection_status"] = "ALREADY_EXECUTED"
        saved = record(rid, "experiment_candidate", candidate)
        candidates.append(saved)
    return {
        "hypothesis_set_id": request.hypothesis_set_id,
        "world_id": world_id,
        "candidates": candidates,
        "budget": budget_state(rid),
        "information_value_method": "heuristic_discrimination_index",
        "bayesian_eig": "NOT_ESTIMABLE",
    }


def rank(rid):
    budget = budget_state(rid)
    if not budget:
        raise ValueError("Generate candidates and allocate a budget first")
    completed = {
        x.get("candidate_id") for x in records(rid, "experiment_execution") if x.get("status") == "COMPLETED"
    }
    completed_count = len(completed)
    candidates = records(rid, "experiment_candidate")
    for candidate in candidates:
        cost = candidate["required_resources"]
        candidate["affordable"] = all(cost[k] <= budget["remaining"].get(k, 0) + 1e-9 for k in cost)
        if candidate["experiment_candidate_id"] in completed:
            candidate["feasibility_status"] = "INFEASIBLE"
            candidate["selection_status"] = "ALREADY_EXECUTED"
        elif not candidate["affordable"]:
            candidate["feasibility_status"] = "BUDGET_EXCEEDED"
            candidate["selection_status"] = "REJECTED_BUDGET"
        else:
            candidate["selection_status"] = "RANKED"
    if completed_count >= budget["allocation"].get("maximum_experiments", 3):
        eligible = []
    else:
        eligible = [
            x
            for x in candidates
            if x["feasibility_status"] in ("FEASIBLE", "FEASIBLE_WITH_WARNINGS")
            and x.get("affordable")
            and x["experiment_candidate_id"] not in completed
        ]
    eligible.sort(
        key=lambda x: (
            -x["decision_utility"]["value"],
            x["estimated_cost"]["experiment"],
            x["experiment_candidate_id"],
        )
    )
    decision = {
        "decision_id": uid("decision"),
        "investigation_id": rid,
        "hypothesis_set_id": candidates[0]["hypothesis_set_id"] if candidates else None,
        "candidate_experiment_ids": [x["experiment_candidate_id"] for x in candidates],
        "rejected_candidate_ids": [x["experiment_candidate_id"] for x in candidates if x not in eligible],
        "selected_experiment_id": eligible[0]["experiment_candidate_id"] if eligible else None,
        "decision_criteria": [
            "feasibility",
            "remaining multidimensional budget",
            "heuristic discrimination",
            "transparent cost and risk",
        ],
        "selection_reason": "Highest configured transparent utility among feasible, affordable, unexecuted candidates"
        if eligible
        else "No useful affordable feasible candidate remains",
        "alternatives_considered": [
            {
                "id": x["experiment_candidate_id"],
                "status": x["selection_status"],
                "utility": x["decision_utility"],
                "feasibility": x["feasibility_status"],
            }
            for x in candidates
        ],
        "budget_state": budget,
        "policy_version": POLICY,
        "created_at": stamp(),
        "stopping_status": "CONTINUE"
        if eligible
        else "MAXIMUM_EXPERIMENT_COUNT_REACHED"
        if completed_count >= budget["allocation"].get("maximum_experiments", 3)
        else "REMAINING_BUDGET_INSUFFICIENT",
    }
    record(rid, "experiment_decision", decision, key=decision["decision_id"])
    return decision


def reserve(rid, candidate_id, idempotency_key):
    with LOCK:
        candidate = get_record(rid, candidate_id)
        prior = next(
            (x for x in records(rid, "budget_ledger") if x.get("idempotency_key") == idempotency_key), None
        )
        if prior:
            return prior
        budget = budget_state(rid)
        if not budget:
            raise ValueError("No active investigation budget")
        if candidate["feasibility_status"] != "FEASIBLE":
            raise ValueError("Candidate is not feasible")
        amounts = candidate["required_resources"]
        if any(amounts[k] > budget["remaining"].get(k, 0) + 1e-9 for k in amounts):
            raise ValueError("Candidate exceeds the remaining budget")
        ledger = {
            "ledger_id": uid("ledger"),
            "investigation_id": rid,
            "candidate_id": candidate_id,
            "idempotency_key": idempotency_key,
            "state": "RESERVED",
            "amounts": amounts,
            "actual": {},
            "created_at": stamp(),
        }
        # SQLite write lock makes reservation atomic across concurrent server processes.
        st = runtime().store
        with st.lock, st.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute(
                "SELECT body FROM records WHERE run_id=? AND kind='budget_ledger'", (rid,)
            ).fetchall()
            spent = {k: 0.0 for k in amounts}
            reserved = {k: 0.0 for k in amounts}
            for row in rows:
                item = json.loads(row[0])
                if item.get("state") == "RESERVED":
                    for k, v in item.get("amounts", {}).items():
                        reserved[k] = reserved.get(k, 0) + v
                elif item.get("state") == "COMMITTED":
                    for k, v in item.get("actual", {}).items():
                        spent[k] = spent.get(k, 0) + v
            if any(
                amounts[k] + reserved[k] + spent[k] > budget["allocation"].get(k, 0) + 1e-9 for k in amounts
            ):
                db.rollback()
                raise ValueError("Concurrent reservation exhausted a budget dimension")
            item = {**ledger, "record_id": ledger["ledger_id"], "timestamp": ledger["created_at"]}
            db.execute(
                "INSERT INTO records VALUES (?,?,?,?,?,?)",
                (
                    item["record_id"],
                    rid,
                    "budget_ledger",
                    rid,
                    item["timestamp"],
                    json.dumps(item, allow_nan=False),
                ),
            )
            db.commit()
        return ledger


def execute(rid, candidate_id, idempotency_key):
    with LOCK:
        prior = next(
            (x for x in records(rid, "experiment_execution") if x.get("idempotency_key") == idempotency_key),
            None,
        )
        if prior:
            return prior
        candidate = get_record(rid, candidate_id)
        ledger = reserve(rid, candidate_id, idempotency_key)
        execution = record(
            rid,
            "experiment_execution",
            {
                "experiment_id": uid("experiment"),
                "candidate_id": candidate_id,
                "idempotency_key": idempotency_key,
                "experiment_signature": candidate["experiment_signature"],
                "status": "RUNNING",
                "predictions_recorded_before_execution": True,
                "reservation_id": ledger["ledger_id"],
                "started_at": stamp(),
            },
        )
        try:
            if candidate["experiment_type"] == "MATCHED_INTERVENTION":
                request = InterventionRequest(
                    target_id=candidate["target_participants"][0],
                    region_ids=candidate["target_regions"],
                    control_region_ids=[
                        r.region_id
                        for r in regions()[: LongStore().require(candidate["world_id"])["config"]["regions"]]
                        if r.region_id not in candidate["target_regions"]
                    ][:1],
                    onset=LongStore().require(candidate["world_id"]).get("clock", 0),
                    duration=8,
                    magnitude=0.2,
                    mechanism="input",
                    persistent=False,
                    control=candidate["control_configuration"]["type"],
                )
                result = run_intervention(candidate["world_id"], request)
                comparisons = [result["comparison"]]
                observations = result["comparison"]["observation_ids"]
                actual = {}
                for label, oid in observations.items():
                    arr = np.load(
                        LongStore().root / "simulated_observations" / oid / "signal.npy", allow_pickle=False
                    )
                    actual[label] = {
                        "observation_id": oid,
                        "mean": float(np.nanmean(arr)),
                        "shape": list(arr.shape),
                        "origin": "SIMULATED_OBSERVATION",
                        "comparison_id": result["comparison"]["comparison_id"],
                    }
            else:
                store = LongStore()
                world = store.require(candidate["world_id"])
                before_ids = {
                    x["observation_id"]
                    for x in store.all_docs("sim_observations")
                    if x["world_id"] == candidate["world_id"]
                }
                until = min(
                    world["config"]["sessions"] * world["config"]["time_steps"],
                    world["clock"] + world["config"]["time_steps"],
                )
                result = store.advance(candidate["world_id"], until - world["clock"])
                observations_list = [
                    x for x in store.all_docs("sim_observations") if x["world_id"] == candidate["world_id"]
                ]
                fresh = [x for x in observations_list if x["observation_id"] not in before_ids]
                actual = {
                    "observations": [
                        {
                            "observation_id": x["observation_id"],
                            "status": x["status"],
                            "quality": x["quality"],
                            "modality": x["modality"],
                            "origin": "SIMULATED_OBSERVATION",
                        }
                        for x in fresh
                    ]
                }
                comparisons = []
            observation_ids = []
            if comparisons:
                observation_ids = list(observations.values())
            else:
                observation_ids = [x["observation_id"] for x in actual.get("observations", [])]
            analysis_records = []
            graph = Graph()
            for oid in observation_ids:
                analysis = run_analysis(
                    AnalysisRequest(
                        observation_id=oid,
                        config=AnalysisConfig(
                            functional="pearson", bootstrap=0, effective=False, latent=False
                        ),
                    )
                )
                if not analysis["status"].startswith("COMPLETED"):
                    continue
                sync_evidence(graph)
                artifact_id = stable(
                    "eg",
                    N.ANALYSIS_RESULT,
                    {
                        "kind": "analysis_artifact",
                        "id": analysis["analysis_run_id"],
                        "artifact": "functional.npz",
                    },
                )
                evidence = register_evidence(
                    graph,
                    EvidenceInput(
                        source_node_id=artifact_id,
                        evidence_type="DERIVED",
                        description="Computed simulated experiment analysis " + analysis["analysis_run_id"],
                        actor="FUTURE_AGENT",
                    ),
                )
                arrays = AnalysisStore().arrays(analysis["analysis_run_id"], "functional")
                pair_values = []
                if analysis["windows"] and arrays:
                    weights = arrays.get("w0_weights")
                    counts = arrays.get("w0_counts")
                    if weights is not None:
                        labels = analysis["node_ids"]
                        for i in range(len(labels)):
                            for j in range(i + 1, len(labels)):
                                value = float(weights[i, j]) if np.isfinite(weights[i, j]) else None
                                if value is None:
                                    continue
                                low = arrays.get("w0_low")
                                high = arrays.get("w0_high")
                                se = arrays.get("w0_se")
                                pair_values.append(
                                    {
                                        "nodes": [labels[i], labels[j]],
                                        "value": value,
                                        "low": float(low[i, j])
                                        if low is not None and np.isfinite(low[i, j])
                                        else None,
                                        "high": float(high[i, j])
                                        if high is not None and np.isfinite(high[i, j])
                                        else None,
                                        "se": float(se[i, j])
                                        if se is not None and np.isfinite(se[i, j])
                                        else None,
                                        "valid_samples": int(counts[i, j]) if counts is not None else 0,
                                    }
                                )
                analysis_records.append(
                    {
                        "analysis": analysis,
                        "observation_id": oid,
                        "evidence_id": evidence["node_id"],
                        "pairs": pair_values,
                    }
                )
            reassessed_set_id = None
            if analysis_records:
                updated_run = runtime().store.get(rid)
                for item in analysis_records:
                    a = item["analysis"]
                    oid = item["observation_id"]
                    meta = LongStore().get_doc("sim_observations", oid)
                    updated_run["analysis_results"][oid] = {**a, "pairs": item["pairs"]}
                    q = a["quality"]
                    q["valid_fraction"] = min((x.get("coverage", 0) for x in q.get("nodes", [])), default=0)
                    q["unusable_nodes"] = [x["id"] for x in q.get("nodes", []) if x.get("flat")]
                    q["warnings"] = a["processing"].get("warnings", [])
                    updated_run["quality"][oid] = q
                    updated_run["uncertainties"][a["analysis_run_id"]] = a["uncertainty"]
                    updated_run["evidence"][a["analysis_run_id"]] = {
                        "evidence_id": item["evidence_id"],
                        "analysis_run_id": a["analysis_run_id"],
                    }
                    if not any(
                        x.get("observation_id") == oid for x in updated_run["catalog"]["observations"]
                    ):
                        updated_run["catalog"]["observations"].append(
                            {
                                **meta,
                                "origin": "SYNTHETIC",
                                "acquisition": meta.get("acquisition_configuration", {}),
                            }
                        )
                    if not any(
                        x.get("analysis_run_id") == a["analysis_run_id"] for x in updated_run["findings"]
                    ):
                        updated_run["findings"].append(
                            {
                                "analysis_run_id": a["analysis_run_id"],
                                "observation_id": oid,
                                "participant_id": a["participant_id"],
                                "modality": a["modality"],
                                "origin": "SYNTHETIC_EXPERIMENT",
                            }
                        )
                reassessment = generate_reasoning(updated_run)
                reassessed_set_id = reassessment["set_id"]
            outcome = {
                "outcome_id": uid("outcome"),
                "experiment_id": execution["experiment_id"],
                "candidate_id": candidate_id,
                "predicted_outcomes": candidate["predicted_outcomes"],
                "actual": actual,
                "comparisons": comparisons,
                "comparison_method": "Actual environment observation summary; qualitative predictions compared by signature",
                "execution_source": "existing longitudinal simulator",
                "origin": "SYNTHETIC",
                "provenance": {
                    "world_id": candidate["world_id"],
                    "observation_ids": [
                        v["observation_id"]
                        for v in actual.values()
                        if isinstance(v, dict) and "observation_id" in v
                    ]
                    + [v["observation_id"] for v in actual.get("observations", [])],
                },
                "created_at": stamp(),
            }
            graph_sync = sync_evidence(Graph())
            graph_nodes = []
            graph_observation_refs = {
                label: item["observation_id"]
                for label, item in actual.items()
                if isinstance(item, dict) and item.get("observation_id")
            }
            graph_observation_refs.update(
                {
                    f"acquisition_{index + 1}": item["observation_id"]
                    for index, item in enumerate(actual.get("observations", []))
                }
            )
            with graph.transaction() as db:
                experiment_node = graph.put_node(
                    db,
                    N.EXPERIMENTAL_OUTCOME,
                    {"kind": "active_experiment", "id": execution["experiment_id"]},
                    "Active experiment · " + execution["experiment_id"],
                    "SYNTHETIC_OBSERVATION",
                    {
                        "investigation_id": rid,
                        "candidate_id": candidate_id,
                        "world_id": candidate["world_id"],
                        "observation_ids": graph_observation_refs,
                        "comparison_ids": [x["comparison_id"] for x in comparisons],
                        "status": "COMPLETED",
                        "origin": "SYNTHETIC",
                    },
                    "1",
                    actor="FUTURE_AGENT",
                )
                graph_nodes.append(experiment_node)
                for oid in observation_ids:
                    version_node = stable(
                        "eg", N.OBSERVATION_VERSION, {"kind": "observation_version", "id": oid}
                    )
                    if db.execute("SELECT 1 FROM eg_nodes WHERE id=?", (version_node,)).fetchone():
                        graph.edge(
                            db,
                            experiment_node,
                            version_node,
                            Relation.DERIVED_FROM,
                            "Observed output of active experiment",
                            "FUTURE_AGENT",
                        )
                for comparison_item in comparisons:
                    comparison_node = stable(
                        "eg",
                        N.EXPERIMENTAL_OUTCOME,
                        {"kind": "experimental_comparison", "id": comparison_item["comparison_id"]},
                    )
                    graph_nodes.append(comparison_node)
                    if db.execute("SELECT 1 FROM eg_nodes WHERE id=?", (comparison_node,)).fetchone():
                        graph.edge(
                            db,
                            experiment_node,
                            comparison_node,
                            Relation.DERIVED_FROM,
                            "Matched simulator branch comparison",
                            "FUTURE_AGENT",
                        )
            outcome["evidence_graph"] = {
                "sync": graph_sync,
                "experimental_outcome_node_ids": graph_nodes,
                "reasoning_set_id": reassessed_set_id or candidate["hypothesis_set_id"],
                "hypothesis_reassessment": "Existing Increment 7 reasoning service generated a new scoped set from computed experiment analyses."
                if reassessed_set_id
                else "No usable derived analysis was available for reassessment.",
            }
            outcome["analyses"] = [
                {
                    "analysis_run_id": x["analysis"]["analysis_run_id"],
                    "status": x["analysis"]["status"],
                    "observation_id": x["observation_id"],
                    "evidence_id": x["evidence_id"],
                    "usable_pair_estimates": len(x["pairs"]),
                }
                for x in analysis_records
            ]
            outcome["prediction_comparisons"] = [
                {
                    "prediction_id": p["prediction_id"],
                    "hypothesis_id": p["hypothesis_id"],
                    "status": "NOT_SCOREABLE",
                    "reason": "The persisted prediction is qualitative and has no calibrated interval or numeric outcome model.",
                }
                for p in candidate["predicted_outcomes"]
            ]
            outcome = record(rid, "actual_outcome", outcome)
            runtime().store.update_record(
                ledger["ledger_id"],
                {"state": "COMMITTED", "actual": ledger["amounts"], "settled_at": stamp()},
            )
            execution = runtime().store.update_record(
                execution["record_id"],
                {"status": "COMPLETED", "outcome_id": outcome["record_id"], "finished_at": stamp()},
            )
            record(
                rid,
                "active_round",
                {
                    "round": len(records(rid, "active_round")) + 1,
                    "candidate_id": candidate_id,
                    "execution_id": execution["record_id"],
                    "outcome_id": outcome["record_id"],
                    "status": "COMPLETED",
                    "created_at": stamp(),
                },
            )
            return execution
        except Exception as exc:
            runtime().store.update_record(
                ledger["ledger_id"],
                {
                    "state": "COMMITTED",
                    "actual": {k: v * 0.1 for k, v in ledger["amounts"].items()},
                    "failure_charge": "10% reserved resources",
                    "settled_at": stamp(),
                },
            )
            return runtime().store.update_record(
                execution["record_id"], {"status": "FAILED", "error": str(exc), "finished_at": stamp()}
            )


def stopping(rid):
    decisions = records(rid, "experiment_decision")
    budget = budget_state(rid)
    latest = decisions[-1] if decisions else None
    if not budget:
        return {"status": "SCIENTIFIC_ABSTENTION", "reason": "No active investigation budget"}
    candidates = records(rid, "experiment_candidate")
    completed = {
        x.get("candidate_id") for x in records(rid, "experiment_execution") if x.get("status") == "COMPLETED"
    }
    if len(completed) >= budget["allocation"].get("maximum_experiments", 3):
        return {
            "status": "MAXIMUM_EXPERIMENT_COUNT_REACHED",
            "reason": "Configured experiment-count limit reached",
            "budget": budget,
        }
    useful = [
        c
        for c in candidates
        if c["experiment_candidate_id"] not in completed
        and c.get("feasibility_status") == "FEASIBLE"
        and all(c["required_resources"][k] <= budget["remaining"].get(k, 0) for k in c["required_resources"])
    ]
    threshold = budget["allocation"].get("minimum_discrimination", 0.05)
    useful = [c for c in useful if c["expected_information_value"]["heuristic"]["value"] >= threshold]
    return {
        "status": "CONTINUE"
        if useful
        else "LOW_EXPECTED_INFORMATION_VALUE"
        if candidates
        else "NO_INFORMATIVE_EXPERIMENT_AVAILABLE",
        "reason": "A feasible affordable candidate exceeds the configured discrimination threshold"
        if useful
        else "No remaining candidate meets feasibility, budget, and configured discrimination conditions",
        "remaining_hypotheses": latest.get("hypothesis_set_id") if latest else None,
        "remaining_candidates": len(useful),
        "budget": budget,
        "stopping_rule": {
            "minimum_heuristic_discrimination": threshold,
            "note": "Configured policy value, not a universal Bayesian EIG threshold",
        },
    }


def recover(rid=None):
    st = runtime().store
    affected = []
    for execution in (
        st.records(rid, "experiment_execution")
        if rid
        else [x for run in st.list() for x in st.records(run["investigation_id"], "experiment_execution")]
    ):
        if execution.get("status") == "RUNNING":
            reservation = st.record_get(execution.get("reservation_id"))
            if reservation and reservation.get("state") == "RESERVED":
                st.update_record(
                    reservation["record_id"],
                    {
                        "state": "COMMITTED",
                        "actual": {k: v * 0.1 for k, v in reservation["amounts"].items()},
                        "failure_charge": "10% reserved resources after interrupted execution",
                        "settled_at": stamp(),
                    },
                )
            st.update_record(
                execution["record_id"],
                {
                    "status": "FAILED_RECOVERED",
                    "recovery": "Replan from persisted experiment history; partial execution charged 10%",
                    "finished_at": stamp(),
                },
            )
            affected.append(execution["record_id"])
    return affected
