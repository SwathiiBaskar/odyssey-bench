"""Persistent sequential benchmark runner; scenarios and trials use isolated seeds."""

import hashlib
import json
import threading
import time
import uuid
import traceback
import numpy as np
from concurrent.futures import ThreadPoolExecutor
from ..investigator.contracts import Objective
from ..investigator.routes import runtime
from ..analysis_service import METHOD_VERSION
from ..long_store import LongStore
from ..models import resolved_data_dir
from ..evaluation.metrics import evaluate_investigation
from ..evaluation.scenarios import generate
from ..evaluation.schemas import ScenarioRequest
from ..evaluation.store import EvaluationStore, stamp

POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="benchmark-runner")
RUN_LOCK = threading.RLock()
VERSION = "benchmark-runner/1.0.0"


def sha(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def create_run(config):
    st = EvaluationStore()
    rid = "benchmark-" + uuid.uuid4().hex
    body = {
        "benchmark_run_id": rid,
        "configuration": config.model_dump(),
        "status": "CREATED",
        "runner_version": VERSION,
        "created_at": stamp(),
        "updated_at": stamp(),
        "next_trial_index": 0,
        "trial_ids": [],
        "failed_trials": [],
        "aggregate": None,
    }
    st.put("benchmark_run", rid, body, immutable=False)
    return body


def start(rid):
    st = EvaluationStore()
    doc = st.get(rid, "benchmark_run")
    if not doc:
        raise KeyError("Benchmark run not found")
    with RUN_LOCK:
        if doc["status"] == "COMPLETED":
            return doc
        if doc["status"] == "RUNNING":
            return doc
        if doc["status"] not in ("CREATED", "PAUSED", "PARTIAL", "FAILED"):
            raise ValueError("Benchmark run cannot be resumed from " + doc["status"])
        st.update(rid, {"status": "RUNNING", "updated_at": stamp()})
        POOL.submit(execute, rid)
    return st.get(rid)


def execute(rid):
    st = EvaluationStore()
    doc = st.get(rid, "benchmark_run")
    if not doc:
        return
    cfg = doc["configuration"]
    total = len(cfg["families"]) * cfg["trials_per_family"] * len(cfg["agent_ids"])
    index = doc.get("next_trial_index", 0)
    try:
        while index < total:
            if st.get(rid, "benchmark_run").get("status") == "CANCELLED":
                return
            family = cfg["families"][(index // len(cfg["agent_ids"])) // cfg["trials_per_family"]]
            trial_no = (index // len(cfg["agent_ids"])) % cfg["trials_per_family"]
            agent = cfg["agent_ids"][index % len(cfg["agent_ids"])]
            agent_info = registered_agents().get(agent)
            if not agent_info:
                raise ValueError("Only actually registered agents can run benchmarks: " + agent)
            scenario = generate(
                ScenarioRequest(
                    family=family,
                    seed=(cfg["seed"] + trial_no + cfg["families"].index(family) * 1009) % (2**32),
                    difficulty=cfg["difficulty"],
                    split=cfg["split"],
                )
            )
            trial_id = "trial-" + uuid.uuid4().hex
            trial = {
                "trial_id": trial_id,
                "benchmark_run_id": rid,
                "scenario_id": scenario["scenario_id"],
                "family": family,
                "trial_number": trial_no + 1,
                "agent_id": agent,
                "agent_version": agent_info["version"],
                "status": "RUNNING",
                "created_at": stamp(),
            }
            st.put("benchmark_trial", trial_id, trial, rid, immutable=False)
            rt = runtime()
            objective = Objective.model_validate(scenario["investigation_objective"])
            research = rt.create(objective)
            investigation_id = research["investigation_id"]
            rt.launch(investigation_id)
            deadline = time.monotonic() + objective.maximum_runtime + 120
            while time.monotonic() < deadline:
                current = rt.store.get(investigation_id)
                if current["status"] in {
                    "COMPLETED",
                    "COMPLETED_WITH_WARNINGS",
                    "BLOCKED",
                    "FAILED",
                    "CANCELLED",
                }:
                    break
                if current["status"] == "PAUSED":
                    worker = rt.workers.get(investigation_id)
                    if worker and worker.is_alive():
                        worker.join(timeout=1)
                    if not (worker and worker.is_alive()):
                        rt.launch(investigation_id, resume=True)
                time.sleep(0.1)
            else:
                current = rt.store.get(investigation_id)
            report = rt.store.record_get(current.get("report_id")) if current.get("report_id") else None
            trajectory = build_trajectory(rt, investigation_id)
            world = LongStore().require(scenario["world_id"])
            manifest = {
                "run_id": investigation_id,
                "benchmark_run_id": rid,
                "scenario_id": scenario["scenario_id"],
                "scenario_version": scenario["scenario_version"],
                "scenario_seed_hash": scenario["seed_manifest"]["scenario_seed_hash"],
                "event_schedule_hash": scenario["seed_manifest"]["event_schedule_hash"],
                "acquisition_configuration_hash": sha(scenario["acquisition_configuration"]),
                "environment_generator_version": world["generator_version"],
                "agent_id": agent,
                "agent_version": agent_info["version"],
                "agent_policy_version": agent_info["policy_version"],
                "agent_configuration_hash": sha(objective.model_dump()),
                "agent_seed": objective.investigation_seed,
                "tool_registry_version": sha(sorted(rt.gateway.registry)),
                "analysis_method_version": METHOD_VERSION,
                "evaluator_version": "independent-evaluator/1.0.0",
                "metric_schema_version": "metric-schema/1.0.0",
                "dataset_versions": [],
                "observation_artifact_checksums": {
                    o["observation_id"]: o.get("checksum")
                    for o in current.get("catalog", {}).get("observations", [])
                },
                "initial_state_hash": scenario["scenario_identity_hash"],
                "final_state_hash": world.get("snapshot_id"),
                "action_trajectory_hash": trajectory["trajectory_hash"],
                "report_hash": report.get("checksum") if report else None,
                "package_lock_hash": package_hash(),
                "created_at": stamp(),
            }
            st.put("run_manifest", "manifest-" + investigation_id, manifest, rid, immutable=True)
            st.put("action_trajectory", "trajectory-" + investigation_id, trajectory, rid, immutable=True)
            evaluation = evaluate_investigation(
                investigation_id, scenario["scenario_id"], rid, agent, agent_info["version"]
            )
            finished = {
                **trial,
                "status": "COMPLETED" if report else "PARTIAL",
                "investigation_id": investigation_id,
                "evaluation_id": evaluation["evaluation_id"],
                "manifest_id": investigation_id,
                "trajectory_id": investigation_id,
                "report_checksum": report.get("checksum") if report else None,
                "finished_at": stamp(),
            }
            st.update(trial_id, finished)
            doc = st.get(rid, "benchmark_run")
            doc["trial_ids"].append(trial_id)
            index += 1
            st.update(rid, {"next_trial_index": index, "trial_ids": doc["trial_ids"], "updated_at": stamp()})
        aggregate = aggregate_run(rid)
        st.update(
            rid,
            {"status": "COMPLETED", "aggregate": aggregate, "completed_at": stamp(), "updated_at": stamp()},
        )
    except Exception as exc:
        doc = st.get(rid, "benchmark_run")
        st.update(
            rid,
            {
                "status": "PARTIAL" if doc.get("trial_ids") else "FAILED",
                "error": type(exc).__name__ + ": " + str(exc),
                "error_traceback": traceback.format_exc(),
                "next_trial_index": index,
                "updated_at": stamp(),
            },
        )


def registered_agents():
    rt = runtime()
    return {
        "reference-investigator": {
            "agent_id": "reference-investigator",
            "name": "Reference investigator",
            "version": "1.0.0",
            "policy_version": rt.policy.POLICY,
            "provider": "deterministic",
            "registered_at": "application startup",
            "source": "existing runtime policy",
        }
    }


def package_hash():
    root = resolved_data_dir().parent
    # Package metadata are optional in editable installations; record available lockfiles only.
    candidates = [
        root / "frontend" / "package-lock.json",
        root / "backend" / "requirements.txt",
        root / "backend" / "pyproject.toml",
    ]
    return sha({p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in candidates if p.is_file()})


def build_trajectory(rt, rid):
    records = []
    for kind in (
        "event",
        "tool_call",
        "decision",
        "memory",
        "checkpoint",
        "experiment_execution",
        "actual_outcome",
        "budget_ledger",
    ):
        for item in rt.store.records(rid, kind):
            records.append({"kind": kind, "record": item})
    records.sort(
        key=lambda x: (
            x["record"].get("timestamp")
            or x["record"].get("started_at")
            or x["record"].get("created_at")
            or "",
            x["kind"],
        )
    )
    actions = [
        {
            "sequence": i + 1,
            "action_id": x["record"].get("record_id"),
            "kind": x["kind"],
            "status": x["record"].get("status") or x["record"].get("kind"),
            "tool": x["record"].get("tool_id"),
            "rationale": x["record"].get("reason") or x["record"].get("decision_rationale"),
            "references": [v for k, v in x["record"].items() if k.endswith("_id") and isinstance(v, str)],
        }
        for i, x in enumerate(records)
    ]
    return {"run_id": rid, "actions": actions, "trajectory_hash": sha(actions), "created_at": stamp()}


def aggregate_run(rid):
    st = EvaluationStore()
    trials = st.list("benchmark_trial", rid)
    evaluations = [st.get(t["evaluation_id"], "evaluation") for t in trials if t.get("evaluation_id")]
    metric_ids = sorted({m["metric_id"] for e in evaluations for m in e["metric_results"]})
    aggregate = {}
    for key in metric_ids:
        vals = [
            m["value"]
            for e in evaluations
            for m in e["metric_results"]
            if m["metric_id"] == key
            and m["status"] == "AVAILABLE"
            and isinstance(m.get("value"), (int, float))
        ]
        interval = None
        if len(vals) >= 10:
            rng = np.random.default_rng(int(hashlib.sha256((rid + key).encode()).hexdigest()[:8], 16))
            means = np.mean(rng.choice(np.asarray(vals), size=(2000, len(vals)), replace=True), axis=1)
            interval = [float(np.quantile(means, 0.025)), float(np.quantile(means, 0.975))]
        aggregate[key] = {
            "n": len(vals),
            "unevaluable": sum(
                m["status"] != "AVAILABLE"
                for e in evaluations
                for m in e["metric_results"]
                if m["metric_id"] == key
            ),
            "mean": float(np.mean(vals)) if vals else None,
            "median": float(np.median(vals)) if vals else None,
            "sd": float(np.std(vals, ddof=1)) if len(vals) > 1 else None,
            "ci95": interval,
            "method": "paired trial bootstrap over trial-level values; CI withheld for fewer than 10 evaluable trials",
        }
    report = {
        "benchmark_run_id": rid,
        "trial_count": len(trials),
        "completed_trials": sum(t["status"] == "COMPLETED" for t in trials),
        "failed_trials": sum(t["status"] != "COMPLETED" for t in trials),
        "metrics": aggregate,
        "agent_ids": sorted({t["agent_id"] for t in trials}),
        "generated_at": stamp(),
    }
    report_id = "benchmark-report-" + uuid.uuid4().hex
    st.put("benchmark_report", report_id, report, rid, immutable=True)
    return {**report, "report_id": report_id}


def recover():
    st = EvaluationStore()
    for run in st.list("benchmark_run"):
        if run["status"] == "RUNNING":
            st.update(
                run["benchmark_run_id"],
                {
                    "status": "PAUSED",
                    "recovery_note": "Benchmark worker interrupted; resume from next durable trial index.",
                },
            )
