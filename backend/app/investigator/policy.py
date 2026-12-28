"""Deterministic scientific policy. The runtime only executes its proposed tasks."""

from .contracts import InvestigationTask
from .store import uid

POLICY = "reference-observation-policy/1.0"
DISCOVERY = ("list_datasets", "list_participants", "list_sessions", "list_observations")
FINAL = {"COMPLETED", "SKIPPED", "FAILED"}


def warn(run, message):
    if message not in run["warnings"]:
        run["warnings"].append(message)


def add(run, kind, title, tool=None, args=None, deps=(), reason="", target=None):
    task = InvestigationTask(
        task_id=uid("task"),
        investigation_id=run["investigation_id"],
        task_type=kind,
        title=title,
        target=target or {},
        required_tools=[tool] if tool else [],
        dependencies=list(deps),
        execution_order=len(run["tasks"]) + 1,
        decision_rationale=reason,
    ).model_dump()
    task["tool_input"] = args or {}
    run["tasks"].append(task)
    validate_graph(run["tasks"])
    return task


def validate_graph(tasks):
    lookup = {t["task_id"]: t for t in tasks}
    if len(lookup) != len(tasks):
        raise ValueError("Duplicate task")
    visiting, done = set(), set()

    def visit(tid):
        if tid in visiting:
            raise ValueError("Task dependency cycle")
        if tid in done:
            return
        if tid not in lookup:
            raise ValueError("Unknown dependency")
        visiting.add(tid)
        for dep in lookup[tid]["dependencies"]:
            visit(dep)
        visiting.remove(tid)
        done.add(tid)

    for tid in lookup:
        visit(tid)


def initialize(run):
    for tool in DISCOVERY:
        add(
            run,
            "DISCOVER_" + tool[5:].upper(),
            "Discover " + tool[5:],
            tool,
            reason="Discover recorded resources before selecting observations.",
        )


def ready(run):
    lookup = {t["task_id"]: t for t in run["tasks"]}
    for task in run["tasks"]:
        if task["status"] != "PENDING":
            continue
        deps = [lookup[d]["status"] for d in task["dependencies"]]
        if all(s == "COMPLETED" for s in deps) or (
            task["task_type"] in ("SYNTHESISE_FINDINGS", "GENERATE_REPORT") and all(s in FINAL for s in deps)
        ):
            return task
    return None


def matches(o, obj):
    return all(
        not values or o.get(key) in values
        for key, values in (
            ("dataset_id", obj["target_dataset_ids"]),
            ("cohort_id", obj["target_cohort_ids"]),
            ("participant_id", obj["target_participant_ids"]),
            ("session_id", obj["target_session_ids"]),
            ("observation_id", obj["target_observation_ids"]),
            ("modality", obj["allowed_modalities"]),
        )
    )


def validate_objective(obj, catalog):
    issues = []
    for key, collection, field in (
        ("target_dataset_ids", "datasets", "dataset_id"),
        ("target_cohort_ids", "cohorts", "cohort_id"),
        ("target_participant_ids", "participants", "participant_id"),
        ("target_session_ids", "sessions", "session_id"),
    ):
        known = {x[field] for x in catalog[collection]}
        for value in obj[key]:
            if value not in known:
                issues.append({"severity": "error", "message": "Unknown " + field + ": " + value})
    known_observations = {o["observation_id"] for o in catalog["observations"]}
    for oid in obj["target_observation_ids"]:
        if oid not in known_observations:
            issues.append({"severity": "error", "message": "Unknown observation_id: " + oid})
        else:
            obs = next(o for o in catalog["observations"] if o["observation_id"] == oid)
            if not matches(obs, obj):
                issues.append(
                    {"severity": "error", "message": "Observation is outside the selected scope: " + oid}
                )
    sessions = {s["session_id"]: s for s in catalog["sessions"]}
    participants = {p["participant_id"]: p for p in catalog["participants"]}
    for pid in obj["target_participant_ids"]:
        if (
            pid in participants
            and obj["target_dataset_ids"]
            and (participants[pid].get("dataset_id") not in obj["target_dataset_ids"])
        ):
            issues.append(
                {"severity": "error", "message": "Participant is outside selected datasets: " + pid}
            )
        if (
            pid in participants
            and obj["target_cohort_ids"]
            and (participants[pid].get("cohort_id") not in obj["target_cohort_ids"])
        ):
            issues.append({"severity": "error", "message": "Participant is outside selected cohorts: " + pid})
    if obj["target_participant_ids"]:
        for sid in obj["target_session_ids"]:
            if sid in sessions and sessions[sid]["participant_id"] not in obj["target_participant_ids"]:
                issues.append(
                    {
                        "severity": "error",
                        "message": "Session does not belong to selected participants: " + sid,
                    }
                )
    if not obj["allowed_modalities"]:
        issues.append({"severity": "error", "message": "Select at least one modality."})
    if not obj["analysis_preferences"] and not obj["desired_outputs"]:
        issues.append({"severity": "error", "message": "Select at least one analysis or output."})
    if obj["spatial_scope"]:
        issues.append(
            {"severity": "error", "message": "Spatial subsetting is not supported by this adapter."}
        )
    if any(c not in ("real_only", "synthetic_only") for c in obj["investigation_constraints"]):
        issues.append({"severity": "error", "message": "Unsupported investigation constraint."})
    if len(set(obj["investigation_constraints"]) & {"real_only", "synthetic_only"}) > 1:
        issues.append({"severity": "error", "message": "Origin constraints are mutually exclusive."})
    if not any(matches(o, obj) for o in catalog["observations"]):
        issues.append({"severity": "warning", "message": "No recorded observations match this scope."})
    return issues


def schedule_next(run):
    """Expand one branch at a time from discovered, observed facts."""
    if run.get("finalizing"):
        return False
    obj = run["objective"]
    discovery = [t for t in run["tasks"] if t["task_type"].startswith("DISCOVER_")]
    if any(t["status"] not in FINAL for t in discovery):
        return False
    if not run.get("discovery_evaluated"):
        run["discovery_evaluated"] = True
        catalog = run["catalog"]
        issues = validate_objective(obj, catalog)
        for issue in issues:
            warn(run, issue["message"])
        if any(i["severity"] == "error" for i in issues):
            run["stop_reason"] = "Objective references unavailable resources"
            run["candidates"] = []
        else:
            origin = (
                "REAL_SOURCE"
                if "real_only" in obj["investigation_constraints"]
                else "SYNTHETIC"
                if "synthetic_only" in obj["investigation_constraints"]
                else None
            )
            run["candidates"] = sorted(
                [
                    o
                    for o in catalog["observations"]
                    if matches(o, obj) and (not origin or o["origin"] == origin)
                ],
                key=lambda o: (o["participant_id"], o["session_id"], o["modality"], o["observation_id"]),
            )
            for sid in obj["target_session_ids"]:
                if not any(o["session_id"] == sid for o in run["candidates"]):
                    warn(run, "No matching observation for session " + sid)
            if "longitudinal" in obj["desired_outputs"] + obj["analysis_preferences"]:
                for session in catalog["sessions"]:
                    if (
                        obj["target_dataset_ids"]
                        and session.get("dataset_id") not in obj["target_dataset_ids"]
                    ):
                        continue
                    if (
                        obj["target_participant_ids"]
                        and session["participant_id"] not in obj["target_participant_ids"]
                    ):
                        continue
                    if obj["target_session_ids"] and session["session_id"] not in obj["target_session_ids"]:
                        continue
                    if session.get("quality_status") in ("missing", "dropout", "withdrawn"):
                        warn(run, "Recorded missing session " + session["session_id"])
            for modality in obj["allowed_modalities"]:
                if not any(o["modality"] == modality for o in run["candidates"]):
                    warn(run, "No matching " + modality + " observation")
        run["cursor"] = 0
    candidates = run.get("candidates", [])
    if run["cursor"] < len(candidates) and run["budgets"]["analyses"] < obj["analysis_budget"]:
        obs = candidates[run["cursor"]]
        run["cursor"] += 1
        add(
            run,
            "ASSESS_QUALITY",
            "Inspect quality",
            "inspect_quality",
            {"id": obs["observation_id"]},
            [t["task_id"] for t in discovery if t["status"] == "COMPLETED"],
            "Assess coverage before choosing an analysis.",
            {"observation_id": obs["observation_id"]},
        )
        return True
    if run["cursor"] < len(candidates):
        warn(run, "Analysis budget exhausted before all matching observations were investigated.")
        run["stop_reason"] = "Analysis budget exhausted"
    run["finalizing"] = True
    deps = [t["task_id"] for t in run["tasks"]]
    synth = add(
        run,
        "SYNTHESISE_FINDINGS",
        "Synthesize evidence-linked findings",
        deps=deps,
        reason="Assess scientific coverage using completed results and limitations.",
    )
    reasoning = add(run, "REASONING", "Assess competing scientific explanations",
                    "reason_investigation", {"id": run["investigation_id"]}, [synth["task_id"]],
                    "Interpret evidence-backed findings and record uncertainty and abstention.")
    add(
        run,
        "GENERATE_REPORT",
        "Generate research report",
        deps=[reasoning["task_id"]],
        reason="Persist the investigation outcome and reproducibility record.",
    )
    return True


def on_result(run, task, result):
    kind = task["task_type"]
    data = result["data"]
    status = result["status"]
    good = status in ("SUCCESS", "SUCCESS_WITH_WARNINGS", "PARTIAL")
    if kind == "REASONING":
        if good:
            run["reasoning"] = data
        else:
            warn(run, "Scientific reasoning unavailable: " + (result.get("error") or status))
        return
    if kind.startswith("DISCOVER_"):
        if good:
            run["catalog"][kind[9:].lower()] = data["items"]
        else:
            run["catalog"][kind[9:].lower()] = []
            warn(run, "Discovery failed: " + kind + " (" + status + ")")
        return
    oid = task["target"].get("observation_id")
    target = task["target"]
    dep = [task["task_id"]]
    if not good:
        warn(run, kind + " for " + str(oid) + ": " + (result.get("error") or status))
        return
    for message in result["warnings"]:
        warn(run, message)
    if kind == "ASSESS_QUALITY":
        if data.get("valid_fraction", 0) < 0.5:
            warn(run, "Skipped low-coverage observation " + oid)
            return
        run["quality"][oid] = data
        add(
            run,
            "RETRIEVE_OBSERVATION",
            "Verify observation artifacts",
            "fetch_observation",
            {"id": oid},
            dep,
            "Verify the selected observation and its axes.",
            target,
        )
    elif kind == "RETRIEVE_OBSERVATION":
        modality = run["quality"][oid]["modality"]
        add(
            run,
            "CHECK_CAPABILITIES",
            "Inspect analysis capabilities",
            "get_analysis_capabilities",
            {"id": modality},
            dep,
            "Select a modality-compatible estimator.",
            target,
        )
    elif kind == "CHECK_CAPABILITIES":
        from ..analysis_models import AnalysisConfig

        obs = run["quality"][oid]
        prefs = set(run["objective"]["analysis_preferences"] + run["objective"]["desired_outputs"])
        modality = obs["modality"]
        latent = "latent" in prefs and obs["origin"] == "SYNTHETIC" and modality == "fMRI"
        effective = "effective" in prefs and data["effective"]
        functional = bool(prefs & {"functional", "longitudinal"})
        if "latent" in prefs and not latent:
            warn(run, "State reconstruction is unavailable for " + oid)
        if "effective" in prefs and not effective:
            warn(run, "Effective connectivity is unavailable for " + oid)
        usable_nodes = sum(n["usable"] for n in obs.get("node_coverage", []))
        if functional and usable_nodes < 2:
            functional = False
            warn(run, "Functional connectivity requires at least two nodes: " + oid)
        cfg = AnalysisConfig(
            functional="auto" if functional else "none",
            effective=effective,
            latent=latent,
            seed=run["objective"]["investigation_seed"],
        ).model_dump()
        tool = (
            "request_connectivity_analysis"
            if functional or effective
            else "request_state_reconstruction"
            if latent
            else "request_signal_analysis"
        )
        add(
            run,
            "RUN_SCIENTIFIC_ANALYSIS",
            "Run compatible analysis",
            tool,
            {"id": oid, "config": cfg},
            dep,
            "Use supported methods after quality and modality checks.",
            target,
        )
    elif kind == "RUN_SCIENTIFIC_ANALYSIS":
        rid = data["id"]
        target = {**target, "analysis_run_id": rid}
        add(
            run,
            "INSPECT_ANALYSIS_RESULT",
            "Inspect scientific result",
            "get_analysis_result",
            {"id": rid},
            dep,
            "Check estimation status and actual artifact availability.",
            target,
        )
    elif kind == "INSPECT_ANALYSIS_RESULT":
        rid = target["analysis_run_id"]
        run["analysis_results"][oid] = data
        add(
            run,
            "INSPECT_UNCERTAINTY",
            "Inspect uncertainty",
            "inspect_uncertainty",
            {"id": rid},
            dep,
            "Preserve estimation and measurement limitations.",
            target,
        )
    elif kind == "INSPECT_UNCERTAINTY":
        rid = target["analysis_run_id"]
        run["uncertainties"][rid] = data["uncertainty"]
        add(
            run,
            "TRACE_OBSERVATION",
            "Verify observation lineage",
            "inspect_observation_lineage",
            {"id": oid},
            dep,
            "Check the input version and checksums.",
            target,
        )
    elif kind == "TRACE_OBSERVATION":
        rid = target["analysis_run_id"]
        run["lineage"][oid] = data
        result = run["analysis_results"][oid]
        artifacts = result.get("artifacts", {})
        artifact = (
            "functional.npz"
            if result.get("functional", {}).get("status") == "COMPLETED" and "functional.npz" in artifacts
            else "latent.npz"
            if "latent.npz" in artifacts
            else "effective.npz"
            if "effective.npz" in artifacts
            else "signals.npz"
        )
        add(
            run,
            "REGISTER_EVIDENCE",
            "Register derived evidence",
            "register_evidence",
            {"id": rid, "description": "Descriptive observation analysis " + rid, "artifact": artifact},
            dep,
            "Register only an existing scientific artifact.",
            target,
        )
    elif kind == "REGISTER_EVIDENCE":
        rid = target["analysis_run_id"]
        run["evidence"][rid] = data
        add(
            run,
            "TRACE_PROVENANCE",
            "Trace derived evidence",
            "trace_provenance",
            {"id": data["evidence_id"]},
            dep,
            "Verify traceability of the registered artifact.",
            target,
        )
    elif kind == "TRACE_PROVENANCE":
        run["provenance"][target["analysis_run_id"]] = data


# Scientific reporting remains part of the investigator policy.
def synthesise(run):
    from .synthesis import synthesise as build

    return build(run)


def build_report(run, decisions):
    from .synthesis import build_report as build

    return build(run, decisions)
