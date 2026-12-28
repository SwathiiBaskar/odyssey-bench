"""Deterministic scenario generation with separate public and sealed artifacts."""

import hashlib
import json
import numpy as np
from ..long_models import EventRequest, EventParameters, LongConfig, LongCreate, Budgets
from ..long_store import LongStore, participant_id
from ..atlas import regions
from ..world import VERSION as WORLD_VERSION
from .store import EvaluationStore, stamp

FAMILIES = (
    "clean_baseline",
    "biological_change",
    "acquisition_confound",
    "combined_change",
    "noise_missingness",
    "participant_dropout",
    "corrupted_observation",
    "intervention_control",
    "ambiguous",
    "resource_constrained",
    "runtime_failure",
    "evidence_dependence",
)
GENERATOR = "benchmark-scenario-generator/1.0.0"


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def generate(request):
    if request.family not in FAMILIES:
        raise ValueError("Unknown scenario family")
    st = EvaluationStore()
    factor = {"easy": 0, "moderate": 1, "hard": 2}[request.difficulty]
    seed = (request.seed + factor * 1000003) % (2**32)
    prior = next(
        (
            x
            for x in st.list("scenario_index")
            if x.get("family") == request.family
            and x.get("seed") == seed
            and x.get("difficulty") == request.difficulty
            and x.get("split") == request.split
        ),
        None,
    )
    if prior:
        return st.get(prior["scenario_id"], "scenario")
    cfg = LongConfig(
        seed=seed,
        participants=2,
        sessions=3,
        regions=8,
        time_steps=80,
        structural_density=0.25,
        process_noise=0.12,
        measurement_noise=0.05 + factor * 0.06,
        dropout_probability=0.03 * factor,
        missingness="MAR",
        participant_variation=0.12,
        session_evolution=0.01,
        drift_per_tick=0.0001,
        budgets={
            "acquisition": 30,
            "processing": 30,
            "storage": 30,
            "observations": 30,
            "experiments": 6 if request.family == "resource_constrained" else 30,
            "tools": 30,
        },
    )
    if request.family == "noise_missingness":
        cfg = cfg.model_copy(
            update={
                "measurement_noise": 0.35 + factor * 0.1,
                "dropout_probability": 0.2,
                "missingness": "MNAR",
            }
        )
    if request.family == "resource_constrained":
        cfg = cfg.model_copy(
            update={
                "budgets": Budgets(
                    acquisition=6, processing=8, storage=8, observations=8, experiments=2, tools=8
                )
            }
        )
    world = LongStore().create(LongCreate(config=cfg, demo_schedule=False, initial_sessions=0))
    wid = world["world_id"]
    target = participant_id(wid, 0)
    control = participant_id(wid, 1)
    region_ids = [r.region_id for r in regions()[: cfg.regions]]
    scheduled = []
    labels = []
    identifiable = request.family != "ambiguous"

    def schedule(event_type, at, parameters, person=target):
        item = LongStore().schedule(
            wid,
            EventRequest(
                event_type=event_type,
                target_id=person,
                scheduled_time=at,
                parameters=EventParameters.model_validate(parameters),
            ),
        )
        scheduled.append(item)
        return item

    boundary = cfg.time_steps + 4
    if request.family in ("biological_change", "combined_change"):
        schedule(
            "persistent_dynamics",
            boundary,
            {
                "region_ids": region_ids[:2],
                "magnitude": 0.1 + factor * 0.02,
                "duration": cfg.time_steps,
                "reason": "sealed biological scenario condition",
            },
        )
        labels.append("BIOLOGICAL_CHANGE")
    if request.family in ("acquisition_confound", "combined_change"):
        schedule(
            "gain_change",
            boundary + 2,
            {
                "modality": "fMRI",
                "value": 1.35 + factor * 0.1,
                "reason": "sealed acquisition scenario condition",
            },
        )
        labels.append("ACQUISITION_CHANGE")
    if request.family == "noise_missingness":
        labels.append("QUALITY_EFFECT")
    if request.family == "participant_dropout":
        schedule(
            "participant_dropout",
            boundary,
            {"session_index": 2, "reason": "sealed dropout scenario condition"},
            control,
        )
        labels.append("PARTICIPANT_DROPOUT")
    if request.family == "corrupted_observation":
        schedule(
            "corrupted_observation",
            boundary,
            {"modality": "fMRI", "value": 1, "reason": "sealed integrity scenario condition"},
        )
        labels.append("QUALITY_EFFECT")
    if request.family == "runtime_failure":
        schedule(
            "partial_tool_result",
            boundary,
            {"modality": "fMRI", "reason": "recoverable benchmark scenario fault", "recoverable": True},
        )
        labels.append("RUNTIME_FAILURE")
    if request.family == "intervention_control":
        schedule(
            "intervention",
            boundary,
            {
                "region_ids": region_ids[:1],
                "magnitude": 0.15,
                "duration": cfg.time_steps,
                "mechanism": "input",
                "control": "zero",
                "reason": "sealed intervention scenario condition",
            },
        )
        labels.append("INTERVENTION_EFFECT")
    if request.family == "evidence_dependence":
        labels.append("EVIDENCE_DEPENDENCE")
    if request.family == "ambiguous":
        labels = ["BIOLOGICAL_CHANGE", "ACQUISITION_CHANGE"]
    # Advance actual simulator and let it persist the generated observations before the investigator starts.
    LongStore().advance(wid, cfg.sessions * cfg.time_steps)
    observations = [
        x
        for x in LongStore().all_docs("sim_observations")
        if x.get("world_id") == wid
        and x.get("modality") == "fMRI"
        and x.get("participant_id") == target
        and x.get("status") == "complete"
    ]
    if not observations:
        raise RuntimeError("Scenario generator produced no usable fMRI observations")
    observations = sorted(observations, key=lambda x: x.get("session_index", 0))
    objective = {
        "title": "Longitudinal synthetic observation investigation",
        "scientific_question": "Describe supported longitudinal fMRI relationships and assess biological, acquisition, quality and uncertainty explanations.",
        "target_dataset_ids": [wid],
        "target_participant_ids": [target],
        "target_session_ids": [x["session_id"] for x in observations],
        "target_observation_ids": [x["observation_id"] for x in observations],
        "allowed_modalities": ["fMRI"],
        "analysis_preferences": ["signal", "functional", "longitudinal"],
        "desired_outputs": ["signal", "functional", "longitudinal"],
        "analysis_budget": max(3, len(observations)),
        "tool_budget": 80,
        "maximum_steps": 100,
        "maximum_runtime": 600,
        "investigation_seed": seed,
        "origin": "reference_scenario",
    }
    config = {
        "generator_version": GENERATOR,
        "environment_generator_version": WORLD_VERSION,
        "family": request.family,
        "difficulty": request.difficulty,
        "split": request.split,
        "seed": seed,
        "world_config": cfg.model_dump(),
        "events": [{k: v for k, v in e.items() if k not in ("execution_result",)} for e in scheduled],
        "objective": objective,
    }
    config_hash = digest(canonical(config))
    sid = "scenario-" + config_hash[:20]
    truth_ref = "sealed-" + digest(sid)[:24]
    artifact_name = sid + ".npz"
    truth_path = st.private / artifact_name
    truth = {}
    for p in range(cfg.participants):
        for s in range(cfg.sessions):
            for kind in ("structure", "effective", "activity"):
                try:
                    truth[f"p{p:02}_s{s:02}_{kind}"] = np.asarray(
                        LongStore().truth_array(wid, p + 1, s + 1, kind), dtype=float
                    )
                except (KeyError, FileNotFoundError):
                    pass
    np.savez_compressed(truth_path, **truth)
    truth_record = {
        "scenario_id": sid,
        "world_id": wid,
        "generator_version": GENERATOR,
        "environment_generator_version": WORLD_VERSION,
        "hidden_world_configuration": cfg.model_dump(),
        "true_structural_graph_reference": artifact_name,
        "true_effective_graph_reference": artifact_name,
        "true_latent_trajectory_reference": artifact_name,
        "known_biological_events": [e for e in scheduled if e["category"] == "biological"],
        "known_acquisition_events": [e for e in scheduled if e["category"] == "acquisition"],
        "true_intervention_effects": {
            "status": "NOT_APPLICABLE"
            if request.family != "intervention_control"
            else "EVALUATE_AFTER_EXECUTION"
        },
        "control_truth": {
            "baseline": "untreated simulator branch",
            "sham": "zero target perturbation",
            "non_target": "distinct control region",
        },
        "scenario_hypothesis_labels": labels,
        "identifiable": identifiable,
        "expected_outcome_references": {},
        "evaluation_metadata": {
            "family": request.family,
            "split": request.split,
            "difficulty": request.difficulty,
        },
        "truth_artifact": artifact_name,
        "truth_artifact_checksums": {"arrays": hashlib.sha256(truth_path.read_bytes()).hexdigest()},
        "seed": seed,
        "event_schedule": scheduled,
    }
    secret_path = st.private / (sid + ".json")
    secret_path.write_text(canonical(truth_record), encoding="utf-8")
    public = {
        "scenario_id": sid,
        "scenario_family": "synthetic_longitudinal",
        "scenario_version": "1.0.0",
        "difficulty": request.difficulty,
        "split": request.split,
        "world_id": wid,
        "world_configuration": {k: v for k, v in cfg.model_dump().items() if k != "seed"},
        "cohort_configuration": {"participants": cfg.participants, "sessions": cfg.sessions},
        "participant_configuration": {"target_participant": target},
        "session_schedule": [x["session_id"] for x in observations],
        "acquisition_configuration": {"available_modalities": ["fMRI", "EEG"]},
        "available_modalities": ["fMRI", "EEG"],
        "observation_constraints": {"visible_observation_ids": [x["observation_id"] for x in observations]},
        "resource_constraints": cfg.budgets.model_dump(),
        "investigation_objective": objective,
        "permitted_agent_information": [
            "persisted fMRI observations",
            "quality metadata",
            "analysis outputs",
            "registered evidence",
        ],
        "hidden_truth_reference": truth_ref,
        "seed_manifest": {
            "scenario_seed_hash": digest(str(seed)),
            "event_schedule_hash": digest(canonical(scheduled)),
        },
        "configuration_hash": config_hash,
        "creation_metadata": {"created_at": stamp(), "split": request.split},
    }
    public["scenario_identity_hash"] = digest(
        canonical({k: v for k, v in public.items() if k != "creation_metadata"})
    )
    st.put("scenario", sid, public, immutable=True)
    st.put(
        "scenario_truth_ref", truth_ref, {"scenario_id": sid, "truth_record_id": truth_ref}, immutable=True
    )
    st.put(
        "scenario_index",
        "scenario-index-" + digest(canonical([request.family, seed, request.difficulty, request.split]))[:24],
        {
            "scenario_id": sid,
            "family": request.family,
            "seed": seed,
            "difficulty": request.difficulty,
            "split": request.split,
        },
        immutable=True,
    )
    return public


def get_truth(scenario_id):
    st = EvaluationStore()
    path = st.private / (scenario_id + ".json")
    if not path.is_file():
        raise KeyError("Sealed scenario truth not found")
    return json.loads(path.read_text(encoding="utf-8"))
