"""Persistence and scheduling for longitudinal worlds."""

import json
import os
import tempfile
import threading
from pathlib import Path
import numpy as np
from .storage import Store
from .models import Origin, Session, Participant, Cohort
from .observations import now
from .atlas import regions
from .long_models import LongConfig, EventRequest, CATEGORIES
from .long_engine import (
    VERSION,
    MODALITIES,
    hash_value,
    array_hash,
    world_key,
    participant_id,
    session_id,
    key,
    simulate,
)

LOCK = threading.RLock()


class LongStore(Store):
    def __init__(self, root=None):
        super().__init__(root)
        self.folder = self.root / "longitudinal"
        self.folder.mkdir(exist_ok=True)
        with self.connect() as db:
            for table in (
                "long_worlds",
                "long_snapshots",
                "sim_observations",
                "long_comparisons",
                "observation_lineage",
            ):
                db.execute(
                    f"CREATE TABLE IF NOT EXISTS {table} (id TEXT PRIMARY KEY, document TEXT NOT NULL)"
                )

    def get_doc(self, table, ident):
        if table not in (
            "long_worlds",
            "long_snapshots",
            "sim_observations",
            "long_comparisons",
            "observation_lineage",
        ):
            raise ValueError("Unknown table")
        with self.connect() as db:
            row = db.execute(f"SELECT document FROM {table} WHERE id=?", (ident,)).fetchone()
        return json.loads(row[0]) if row else None

    def all_docs(self, table):
        if table not in (
            "long_worlds",
            "long_snapshots",
            "sim_observations",
            "long_comparisons",
            "observation_lineage",
        ):
            raise ValueError("Unknown table")
        with self.connect() as db:
            rows = db.execute(f"SELECT document FROM {table} ORDER BY id").fetchall()
        return [json.loads(r[0]) for r in rows]

    def put_doc(self, table, ident, doc, immutable=False):
        if table not in (
            "long_worlds",
            "long_snapshots",
            "sim_observations",
            "long_comparisons",
            "observation_lineage",
        ):
            raise ValueError("Unknown table")
        verb = "INSERT OR IGNORE" if immutable else "INSERT OR REPLACE"
        with self.connect() as db:
            db.execute(f"{verb} INTO {table} VALUES (?,?)", (ident, json.dumps(doc, allow_nan=False)))

    def require(self, wid):
        doc = self.get_doc("long_worlds", wid)
        if not doc:
            raise KeyError("Longitudinal world not found")
        return doc

    def create(self, request):
        config = request.config
        if request.initial_sessions > config.sessions:
            raise ValueError("Initial sessions exceed the configured schedule")
        wid = world_key(config, {"demo": request.demo_schedule, "initial_sessions": request.initial_sessions})
        with LOCK:
            existing = self.get_doc("long_worlds", wid)
            if existing:
                return existing
            doc = {
                "world_id": wid,
                "generator_version": VERSION,
                "config": config.model_dump(),
                "clock": 0,
                "events": [],
                "snapshot_id": None,
                "created_at": now(),
                "comparisons": [],
            }
            if request.demo_schedule:
                p = participant_id(wid, 0)
                regions_ids = [r.region_id for r in regions()[: config.regions]]
                boundary = config.time_steps
                examples = []
                if config.sessions > 1:
                    examples += [
                        dict(
                            event_type="persistent_dynamics",
                            target_id=p,
                            scheduled_time=boundary + 2,
                            parameters={
                                "region_ids": regions_ids[:1],
                                "magnitude": 0.08,
                                "reason": "Longitudinal change",
                            },
                        ),
                        dict(
                            event_type="gain_change",
                            target_id=p,
                            scheduled_time=boundary + 4,
                            parameters={"modality": "fMRI", "value": 1.4, "reason": "Scanner gain change"},
                        ),
                    ]
                if config.sessions > 2:
                    examples += [
                        dict(
                            event_type="missing_session",
                            target_id=participant_id(wid, min(1, config.participants - 1)),
                            timing="before_session",
                            session_index=3,
                            parameters={"reason": "Scheduled missed visit"},
                        ),
                        dict(
                            event_type="timeout",
                            target_id=p,
                            scheduled_time=2 * boundary + 1,
                            parameters={"reason": "Simulated timeout", "recoverable": True},
                        ),
                    ]
                for e in examples:
                    doc["events"].append(make_event(doc, EventRequest.model_validate(e), allow_past=True))
            return self._save_snapshot(doc, request.initial_sessions * config.time_steps)

    def schedule(self, wid, request):
        with LOCK:
            doc = self.require(wid)
            event = make_event(doc, request)
            doc["events"].append(event)
            self.put_doc("long_worlds", wid, doc)
            return event

    def advance(self, wid, ticks=None):
        with LOCK:
            doc = self.require(wid)
            config = LongConfig.model_validate(doc["config"])
            end = min(config.sessions * config.time_steps, doc["clock"] + (ticks or config.time_steps))
            return self._save_snapshot(doc, end)

    def replay(self, wid):
        doc = self.require(wid)
        config = LongConfig.model_validate(doc["config"])
        meta, truth, signals = simulate(wid, config, doc["events"], doc["clock"])
        digest = snapshot_hash(meta, truth, signals)
        return {
            "world_id": wid,
            "clock": doc["clock"],
            "snapshot_id": digest,
            "matches": digest == doc["snapshot_id"],
            "initial_state_hash": meta["initial_state_hash"],
            "final_state_hash": meta["final_state_hash"],
        }

    def _save_snapshot(self, doc, clock):
        wid = doc["world_id"]
        config = LongConfig.model_validate(doc["config"])
        meta, truth, signals = simulate(wid, config, doc["events"], clock)
        digest = snapshot_hash(meta, truth, signals)
        snap = f"{wid}:{digest}"
        folder = self.folder / wid
        folder.mkdir(exist_ok=True)
        truth_path = folder / (digest + ".npz")
        if not truth_path.exists():
            atomic_npz(truth_path, truth)
        for obs in meta["observations"]:
            oid = obs["observation_id"]
            path = self.root / "simulated_observations" / oid
            values = signals[obs["array_key"]]
            if not path.exists():
                path.mkdir(parents=True)
                np.save(path / "signal.npy", values, allow_pickle=False)
            record = {
                **obs,
                "world_id": wid,
                "snapshot_id": digest,
                "storage_location": oid,
                "dataset_id": wid,
                "parent_observation_id": None,
                "source_artifact_ids": [wid],
                "processing_status": obs["status"],
                "pipeline_version": VERSION,
                "missingness_summary": {"invalid_cells": obs["quality"]["missing_cells"]},
                "uncertainty_descriptors": {"measurement": "simulated noise", "model": "not estimated"},
                "processing_configuration": obs["acquisition_configuration"],
            }
            self.put_doc("sim_observations", oid, record, immutable=True)
            self.put_doc(
                "observation_lineage",
                oid,
                {
                    "observation_id": oid,
                    "origin": "SIMULATED_OBSERVATION",
                    "participant_id": obs["participant_id"],
                    "session_id": obs["session_id"],
                    "dataset_id": wid,
                    "modality": obs["modality"],
                    "atlas_id": "Schaefer2018" if obs["modality"] == "fMRI" else None,
                    "atlas_version": "100-parcel 7-network" if obs["modality"] == "fMRI" else None,
                    "source_checksum": obs["checksum"],
                    "missingness": record["missingness_summary"],
                    "uncertainty": record["uncertainty_descriptors"],
                    "created_at": now(),
                    "source_artifact_ids": [wid],
                    "parent_observation_id": None,
                    "checksum": obs["checksum"],
                    "pipeline_version": VERSION,
                    "configuration": obs["acquisition_configuration"],
                    "quality": obs["quality"],
                    "status": obs["status"],
                    "snapshot_id": digest,
                },
                immutable=True,
            )
        snapshot = {**meta, "snapshot_id": digest, "world_id": wid, "truth_file": str(truth_path)}
        self.put_doc("long_snapshots", snap, snapshot, immutable=True)
        doc.update(clock=clock, snapshot_id=digest)
        for event in doc["events"]:
            result = meta["event_results"].get(event["event_id"])
            event["execution_status"] = result["status"] if result else "scheduled"
            event["execution_result"] = result
        self.put_doc("long_worlds", wid, doc)
        from .observed_sessions import refresh_observed_sessions
        refresh_observed_sessions(self.root,wid)
        self._save_world_manifest(doc, meta, truth, config)
        return doc

    def _save_world_manifest(self, doc, meta, truth, config):
        wid = doc["world_id"]
        participants = []
        descriptors = []
        actual = {(r["participant_id"], r["session_index"]): r for r in meta["sessions"]}
        for p in range(config.participants):
            pid = participant_id(wid, p)
            sessions = []
            radii = []
            for s in range(config.sessions):
                rec = actual.get((pid, s + 1), {})
                sessions.append(
                    Session(
                        session_id=session_id(wid, p, s),
                        participant_id=pid,
                        session_number=s + 1,
                        origin=Origin.SYNTHETIC,
                        acquisition_protocol="Simulated",
                        quality_status=rec.get("status", "expected"),
                    ).model_dump(mode="json")
                )
                a = truth.get(key(p, s, "effective"))
                radii.append(float(np.max(np.abs(np.linalg.eigvals(a)))) if a is not None else None)
            participants.append(
                Participant(
                    participant_id=pid,
                    source_participant_id=f"p{p + 1:02}",
                    cohort_id=wid,
                    origin=Origin.SYNTHETIC,
                    sessions=sessions,
                    modalities=list(MODALITIES),
                ).model_dump(mode="json")
            )
            descriptors.append(
                {
                    "participant_id": pid,
                    "participant_seed_hex": hash_value([config.seed, "participant", p])[:32],
                    "spectral_radii": radii,
                }
            )
        cohort = Cohort(
            cohort_id=wid,
            cohort_name="Longitudinal " + wid,
            description="Simulated longitudinal cohort",
            cohort_type="synthetic",
            participant_ids=[p["participant_id"] for p in participants],
            provenance={"generator_version": VERSION},
        )
        from .models import WorldConfig

        base = {k: v for k, v in config.model_dump().items() if k in WorldConfig.model_fields}
        manifest = {
            "world_id": wid,
            "generator_version": VERSION,
            "origin": "SYNTHETIC",
            "config": base,
            "root_seed": config.seed,
            "graph_seed": None,
            "latent_dynamics_seed": None,
            "region_ids": [r.region_id for r in regions()[: config.regions]],
            "descriptors": descriptors,
            "participants": participants,
            "cohort": cohort.model_dump(mode="json"),
            "created_at": doc["created_at"],
            "longitudinal": True,
        }
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO worlds VALUES (?,?)", (wid, json.dumps(manifest)))

    def snapshot(self, wid):
        doc = self.require(wid)
        return self.get_doc("long_snapshots", wid + ":" + doc["snapshot_id"])

    def truth_array(self, wid, p, s, kind):
        snap = self.snapshot(wid)
        path = Path(snap["truth_file"])
        name = key(p - 1, s - 1, kind)
        with np.load(path, allow_pickle=False) as f:
            if name not in f:
                raise KeyError("Session has not been simulated")
            a = f[name]
        return np.where(np.isfinite(a), a, None).tolist()


def atomic_npz(path, arrays):
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".npz")
    os.close(fd)
    try:
        np.savez_compressed(tmp, **arrays)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def snapshot_hash(meta, truth, signals):
    return hash_value([meta, array_hash(truth), array_hash(signals)])


def make_event(doc, request, allow_past=False):
    c = LongConfig.model_validate(doc["config"])
    wid = doc["world_id"]
    if request.target_type == "cohort":
        if request.target_id != wid:
            raise ValueError("Unknown cohort")
    elif request.target_id not in [participant_id(wid, p) for p in range(c.participants)]:
        raise ValueError("Unknown participant")
    params = request.parameters
    ids = {r.region_id for r in regions()[: c.regions]}
    if len(set(params.region_ids)) != len(params.region_ids) or not set(params.region_ids) <= ids:
        raise ValueError("Unknown or duplicate region")
    if (
        len(set(params.source_region_ids)) != len(params.source_region_ids)
        or not set(params.source_region_ids) <= ids
    ):
        raise ValueError("Unknown or duplicate source region")
    if (
        request.event_type
        in (
            "intervention",
            "negative_control",
            "neural_input",
            "temporary_perturbation",
            "connectivity_change",
            "persistent_dynamics",
            "participant_change",
        )
        and not params.region_ids
    ):
        raise ValueError("Biological events require selected regions")
    if request.event_type == "tr_change" and (
        params.value < 1 or params.value > c.time_steps or not params.value.is_integer()
    ):
        raise ValueError("TR must be a positive integer number of ticks")
    if request.event_type in ("gain_change", "resolution_change") and params.value <= 0:
        raise ValueError("Gain and resolution must be positive")
    if request.event_type == "gain_change" and params.value > 20:
        raise ValueError("Gain must not exceed 20")
    if request.event_type == "resolution_change" and not 0.5 <= params.value <= 20:
        raise ValueError("Resolution must be between 0.5 and 20 mm")
    if request.event_type == "sensor_drift" and abs(params.value) > 0.02:
        raise ValueError("Baseline drift must be within ±0.02 per tick")
    channels = {f"E{i + 1:02}" for i in range(min(c.regions, 8))}
    if not set(params.channels) <= channels or not set(params.channel_noise) <= channels:
        raise ValueError("Unknown EEG channel")
    if any(not 0 <= v <= 10 for v in params.channel_noise.values()):
        raise ValueError("Channel noise must be between 0 and 10")
    if request.event_type == "noise_change" and not 0 <= params.value <= 10:
        raise ValueError("Noise must be between 0 and 10")
    if params.session_index and params.session_index > c.sessions:
        raise ValueError("Session outside schedule")
    t = request.scheduled_time
    if request.timing in ("before_session", "after_session"):
        if not request.session_index or request.session_index > c.sessions:
            raise ValueError("A valid session index is required")
        t = (request.session_index - (1 if request.timing == "before_session" else 0)) * c.time_steps
    if request.timing == "consequence":
        parent = next((e for e in doc["events"] if e["event_id"] == request.depends_on), None)
        if not parent:
            raise ValueError("Unknown dependency")
        t = parent["effective_time"] + max(1, request.delay)
    if request.depends_on and not any(e["event_id"] == request.depends_on for e in doc["events"]):
        raise ValueError("Unknown dependency")
    if params.session_index and (params.session_index - 1) * c.time_steps < doc["clock"]:
        raise ValueError("Cannot modify an already started session by index")
    if t >= c.sessions * c.time_steps or (not allow_past and t < doc["clock"]):
        raise ValueError("Event must fall within the remaining simulation")
    eid = "evt-" + hash_value([wid, len(doc["events"]), request.model_dump(), t])[:20]
    return {
        "event_id": eid,
        "scenario_id": wid,
        "event_type": request.event_type,
        "category": CATEGORIES[request.event_type],
        "target_type": request.target_type,
        "target_id": request.target_id,
        "scheduled_time": request.scheduled_time,
        "effective_time": t,
        "event_priority": request.priority,
        "event_parameters": params.model_dump(),
        "preconditions": {"target_available": request.require_available},
        "require_available": request.require_available,
        "depends_on": request.depends_on,
        "execution_status": "scheduled",
        "execution_result": None,
        "reversibility": "time_limited"
        if request.event_type in ("neural_input", "temporary_perturbation")
        else "scenario_defined",
        "provenance": {"generator_version": VERSION, "timing": request.timing},
    }
