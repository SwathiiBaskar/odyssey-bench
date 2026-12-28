"""Researcher inspection and synthetic environment controls."""

import numpy as np
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict
from .long_models import LongCreate, EventRequest, AdvanceRequest, InterventionRequest
from .long_store import LongStore, LOCK, make_event, atomic_npz
from .long_engine import VERSION, simulate, hash_value, array_hash, key, participant_id, ordered
from .atlas import regions
from .observations import ObservationStore

router = APIRouter(prefix="/api")


class ValidateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    motion: bool = True


@router.post("/observations/{oid}/validate", status_code=202)
def validate(oid: str, request: ValidateRequest):
    from .observation_jobs import enqueue
    from .scientific_qc import validate_observation

    store = ObservationStore()
    if not store.get("observations", oid):
        raise HTTPException(404, "Real observation not found")
    return enqueue(store, "scientific_qc", oid, lambda: validate_observation(oid, request.motion))


@router.get("/observations/{oid}/validation")
def validation_reports(oid: str):
    return [
        r
        for r in LongStore().all_docs("observation_lineage")
        if r.get("parent_observation_id") == oid and "report" in r
    ]


@router.get("/quality-reports/{qid}/overlay")
def qc_overlay(qid: str):
    store = LongStore()
    record = store.get_doc("observation_lineage", qid)
    if not record or "report" not in record:
        raise HTTPException(404, "Quality report not found")
    path = store.root / "quality_reports" / qid / "overlay.png"
    if not path.exists():
        raise HTTPException(404, "No spatial overlay for this report")
    return FileResponse(path, media_type="image/png")


def perform(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except KeyError as e:
        raise HTTPException(404, str(e)) from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


def state(wid):
    store = LongStore()
    return store, perform(store.require, wid), perform(store.snapshot, wid)


@router.post("/worlds/longitudinal")
def create_world(request: LongCreate):
    return perform(LongStore().create, request)


@router.get("/longitudinal/worlds")
def list_worlds():
    return LongStore().all_docs("long_worlds")


@router.get("/worlds/{wid}/timeline")
def timeline(
    wid: str,
    participant_id: str | None = None,
    modality: str | None = None,
    start: int = Query(0, ge=0),
    stop: int | None = Query(None, ge=0),
):
    _, doc, snap = state(wid)
    config = doc["config"]
    actual = {(r["participant_id"], r["session_index"]): r for r in snap["sessions"]}
    rows = []
    for p in range(config["participants"]):
        pid = f"{wid}-p{p + 1:02}"
        if participant_id and pid != participant_id:
            continue
        for s in range(config["sessions"]):
            a = s * config["time_steps"]
            b = a + config["time_steps"]
            if b <= start or (stop is not None and a >= stop):
                continue
            row = actual.get(
                (pid, s + 1),
                {
                    "participant_id": pid,
                    "session_id": f"{pid}-s{s + 1:02}",
                    "session_index": s + 1,
                    "start": a,
                    "end": b,
                    "status": "expected",
                    "modalities": {},
                    "event_ids": [],
                },
            )
            if row["status"] == "expected" and snap["participants"][p]["withdrawn"]:
                row = {**row, "status": "withdrawn"}
            if modality:
                row = {**row, "modalities": {modality: row["modalities"].get(modality, "expected")}}
            rows.append(row)
    return {
        "clock": doc["clock"],
        "total_ticks": snap["total_ticks"],
        "sessions": rows,
        "events": ordered(doc["events"]),
        "snapshot_id": doc["snapshot_id"],
    }


@router.get("/worlds/{wid}/participants")
def participants(wid: str):
    return state(wid)[2]["participants"]


@router.get("/worlds/{wid}/participants/{pid}/timeline")
def participant_timeline(wid: str, pid: str):
    store, doc, snap = state(wid)
    if not any(p["participant_id"] == pid for p in snap["participants"]):
        raise HTTPException(404, "Participant not found")
    return {
        "participant": next(p for p in snap["participants"] if p["participant_id"] == pid),
        **timeline(wid, pid),
        "observations": [o for o in snap["observations"] if o["participant_id"] == pid],
        "acquisition_history": [a for a in snap["acquisition_history"] if a["participant_id"] == pid],
    }


@router.get("/worlds/{wid}/sessions")
def sessions(wid: str):
    return timeline(wid)["sessions"]


@router.get("/worlds/{wid}/events")
def events(
    wid: str,
    category: str | None = None,
    participant_id: str | None = None,
    start: int = Query(0, ge=0),
    stop: int | None = Query(None, ge=0),
    search: str = "",
):
    doc = perform(LongStore().require, wid)
    return [
        e
        for e in ordered(doc["events"])
        if (not category or e["category"] == category)
        and (not participant_id or e["target_id"] in (participant_id, wid))
        and e["effective_time"] >= start
        and (stop is None or e["effective_time"] < stop)
        and (not search or search.lower() in str(e).lower())
    ]


@router.get("/worlds/{wid}/events/{eid}")
def event_detail(wid: str, eid: str):
    event = next((e for e in events(wid) if e["event_id"] == eid), None)
    if not event:
        raise HTTPException(404, "Event not found")
    return event


@router.post("/worlds/{wid}/events", status_code=201)
def create_event(wid: str, request: EventRequest):
    return perform(LongStore().schedule, wid, request)


@router.post("/worlds/{wid}/advance")
def advance(wid: str, request: AdvanceRequest):
    return perform(LongStore().advance, wid, request.ticks)


@router.post("/worlds/{wid}/replay")
def replay(wid: str):
    return perform(LongStore().replay, wid)


@router.get("/worlds/{wid}/acquisition-configurations")
def configurations(wid: str):
    _, doc, snap = state(wid)
    return {
        "changes": snap["acquisition_history"],
        "observations": [
            {
                "participant_id": o["participant_id"],
                "session_index": o["session_index"],
                "modality": o["modality"],
                "configuration": o["acquisition_configuration"],
                "changes": o["configuration_changes"],
            }
            for o in snap["observations"]
        ],
        "clock": doc["clock"],
    }


@router.get("/worlds/{wid}/quality-history")
def quality_history(wid: str):
    return [
        {
            "observation_id": o["observation_id"],
            "participant_id": o["participant_id"],
            "session_index": o["session_index"],
            "modality": o["modality"],
            "status": o["status"],
            "quality": o["quality"],
        }
        for o in state(wid)[2]["observations"]
    ]


@router.get("/worlds/{wid}/resources")
def resources(wid: str):
    _, doc, snap = state(wid)
    return {"clock": doc["clock"], "budgets": snap["budgets"], "history": snap["resources"]}


@router.get("/worlds/{wid}/failures")
def failures(wid: str):
    _, _, snap = state(wid)
    return {
        "events": [h for h in snap["history"] if h["result"]["status"] != "executed"],
        "resources": [r for r in snap["resources"] if r["status"] != "success"],
        "observations": [o for o in snap["observations"] if o["status"] not in ("complete", "partial")],
    }


@router.get("/worlds/{wid}/inspection/connectivity")
def connectivity(
    wid: str,
    participant: int = Query(1, ge=1),
    session: int = Query(1, ge=1),
    kind: str = "effective",
    phase: str = "end",
):
    store, doc, snap = state(wid)
    c = doc["config"]
    if (
        participant > c["participants"]
        or session > c["sessions"]
        or kind not in ("effective", "structure")
        or phase not in ("start", "end")
    ):
        raise HTTPException(422, "Invalid connectivity selection")
    field = "effective_start" if kind == "effective" and phase == "start" else kind
    values = perform(store.truth_array, wid, participant, session, field)
    return {
        "origin": "SYNTHETIC",
        "visibility": "researcher_inspection",
        "kind": kind,
        "phase": phase,
        "region_ids": [r.region_id for r in regions()[: c["regions"]]],
        "values": values,
        "clock": snap["clock"],
    }


@router.get("/worlds/{wid}/inspection/activity")
def activity(wid: str, participant: int = Query(1, ge=1), session: int = Query(1, ge=1)):
    store, doc, _ = state(wid)
    c = doc["config"]
    if participant > c["participants"] or session > c["sessions"]:
        raise HTTPException(422, "Invalid selection")
    return {
        "origin": "SYNTHETIC",
        "visibility": "researcher_inspection",
        "region_ids": [r.region_id for r in regions()[: c["regions"]]],
        "values": perform(store.truth_array, wid, participant, session, "activity"),
    }


@router.get("/worlds/{wid}/interventions")
def interventions(wid: str):
    return [e for e in events(wid) if e["category"] in ("intervention", "negative_control")]


def intervention_event(wid, request, control=False):
    target = "cohort" if request.target_id == wid else "participant"
    if request.control == "non_target" and (
        not request.control_region_ids or set(request.region_ids) & set(request.control_region_ids)
    ):
        raise ValueError("Non-target controls require distinct control regions")
    return EventRequest(
        event_type="negative_control" if control else "intervention",
        target_type=target,
        target_id=request.target_id,
        scheduled_time=request.onset,
        parameters={
            "region_ids": request.control_region_ids
            if control and request.control == "non_target"
            else request.region_ids,
            "source_region_ids": request.source_region_ids,
            "magnitude": request.magnitude,
            "duration": request.duration,
            "persistent": request.persistent,
            "mechanism": request.mechanism,
            "control": request.control,
            "reason": "Matched simulated experiment",
        },
    )


@router.post("/worlds/{wid}/negative-controls", status_code=201)
def negative_control(wid: str, request: InterventionRequest):
    return perform(lambda: LongStore().schedule(wid, intervention_event(wid, request, True)))


@router.post("/worlds/{wid}/interventions", status_code=201)
def run_intervention(wid: str, request: InterventionRequest):
    def run():
        store = LongStore()
        with LOCK:
            doc = store.require(wid)
            from .long_models import LongConfig

            config = LongConfig.model_validate(doc["config"])
            event = make_event(doc, intervention_event(wid, request))
            control = make_event(
                {**doc, "events": doc["events"] + [event]}, intervention_event(wid, request, True)
            )
            horizon = min(config.sessions * config.time_steps, request.onset + request.duration + 16)
            base = doc["events"]
            branches = {}
            ids = [r.region_id for r in regions()[: config.regions]]
            selected = [ids.index(r) for r in request.region_ids if r in ids]
            p = (
                0
                if request.target_id == wid
                else next(
                    i for i in range(config.participants) if participant_id(wid, i) == request.target_id
                )
            )
            for label, schedule in (
                ("baseline", base),
                ("intervention", base + [event]),
                ("control", base + [control]),
            ):
                meta, _, signals = simulate(wid, config, schedule, horizon)
                values = np.concatenate(
                    [
                        signals[key(p, s, "fMRI")]
                        for s in range((horizon + config.time_steps - 1) // config.time_steps)
                    ],
                    axis=0,
                )[:horizon, selected]
                branches[label] = values
            cid = "cmp-" + hash_value([wid, event["event_id"], control["event_id"]])[:20]
            folder = store.folder / wid
            path = folder / (cid + ".npz")
            atomic_npz(path, branches)
            refs = {}
            for label, values in branches.items():
                oid = "sim-" + hash_value([cid, label, array_hash({label: values})])[:20]
                dest = store.root / "simulated_observations" / oid
                dest.mkdir(parents=True, exist_ok=True)
                if not (dest / "signal.npy").exists():
                    np.save(dest / "signal.npy", values, allow_pickle=False)
                record = {
                    "observation_id": oid,
                    "origin": "SIMULATED_OBSERVATION",
                    "world_id": wid,
                    "participant_id": participant_id(wid, p),
                    "modality": "fMRI",
                    "region_ids": request.region_ids,
                    "shape": list(values.shape),
                    "units": "arbitrary simulation units",
                    "status": "counterfactual",
                    "checksum": array_hash({label: values}),
                    "storage_location": oid,
                    "comparison_id": cid,
                    "source_artifact_ids": [wid],
                    "parent_observation_id": None,
                    "pipeline_version": VERSION,
                }
                store.put_doc("sim_observations", oid, record, True)
                store.put_doc("observation_lineage", oid, record, True)
                refs[label] = oid
            comparison = {
                "comparison_id": cid,
                "world_id": wid,
                "intervention_id": event["event_id"],
                "control_event": control,
                "request": request.model_dump(),
                "participant_id": participant_id(wid, p),
                "region_ids": request.region_ids,
                "horizon": horizon,
                "observation_ids": refs,
                "status": "simulated",
                "matched_random_streams": True,
                "file": str(path),
                "checksum": array_hash(branches),
            }
            store.put_doc("long_comparisons", cid, comparison, True)
            doc["events"].append(event)
            doc["comparisons"].append(cid)
            store.put_doc("long_worlds", wid, doc)
            return {"event": event, "comparison": comparison}

    return perform(run)


@router.get("/worlds/{wid}/counterfactual-comparisons")
def comparisons(wid: str):
    store = LongStore()
    perform(store.require, wid)
    return [c for c in store.all_docs("long_comparisons") if c["world_id"] == wid]


@router.get("/worlds/{wid}/counterfactual-comparisons/{cid}")
def comparison_detail(wid: str, cid: str, start: int = Query(0, ge=0), stop: int | None = Query(None, ge=0)):
    c = LongStore().get_doc("long_comparisons", cid)
    if not c or c["world_id"] != wid:
        raise HTTPException(404, "Comparison not found")
    end = min(c["horizon"], start + 2000) if stop is None else stop
    if start >= end or end > c["horizon"] or end - start > 2000:
        raise HTTPException(422, "Invalid comparison window")
    with np.load(c["file"], allow_pickle=False) as f:
        branches = {
            k: np.where(np.isfinite(f[k][start:end]), f[k][start:end], None).tolist() for k in f.files
        }
    return {**c, "time": list(range(start, end)), "branches": branches}


@router.get("/simulated-observations/{oid}")
def simulated_observation(oid: str, start: int = Query(0, ge=0), stop: int | None = Query(None, ge=0)):
    store = LongStore()
    doc = store.get_doc("sim_observations", oid)
    if not doc:
        raise HTTPException(404, "Simulated observation not found")
    values = np.load(store.root / "simulated_observations" / oid / "signal.npy", mmap_mode="r")
    end = min(len(values), start + 2000) if stop is None else stop
    if start >= end or end > len(values) or end - start > 2000:
        raise HTTPException(422, "Invalid observation window")
    a = np.asarray(values[start:end])
    return {
        "metadata": doc,
        "time": list(range(start, end)),
        "values": np.where(np.isfinite(a), a, None).tolist(),
    }


@router.get("/observations/{oid}/lineage")
def lineage(oid: str):
    store = LongStore()
    existing = store.get_doc("observation_lineage", oid)
    if existing:
        real = ObservationStore().get("observations", oid)
        if real:
            return {
                **existing,
                "participant_id": real["participant_id"],
                "session_id": real["session_id"],
                "dataset_id": real["dataset_id"],
                "modality": real["modality"],
                "source_origin": real["source_origin"],
                "source_files": real["source_files"],
                "atlas_id": real.get("atlas_id"),
                "atlas_version": real.get("atlas_version"),
                "transform_references": [
                    n for n in real["provenance"].get("file_checksums", {}) if n.endswith(".h5")
                ],
                "quality": real["quality_metrics"],
                "missingness": real["missingness_summary"],
                "uncertainty": real["uncertainty_descriptors"],
                "processing_configuration": real["processing_configuration"],
            }
        return existing
    obs = ObservationStore().get("observations", oid)
    if not obs:
        raise HTTPException(404, "Observation not found")
    record = {
        "observation_id": oid,
        "origin": obs["origin"],
        "source_origin": obs["source_origin"],
        "participant_id": obs["participant_id"],
        "session_id": obs["session_id"],
        "dataset_id": obs["dataset_id"],
        "atlas_id": obs.get("atlas_id"),
        "atlas_version": obs.get("atlas_version"),
        "modality": obs["modality"],
        "source_artifact_ids": [s["sha256"] for s in obs["source_files"]],
        "source_files": obs["source_files"],
        "parent_observation_id": obs.get("parent_observation_id"),
        "pipeline_version": obs["artifact_version"],
        "configuration": obs["processing_configuration"],
        "transform_references": [n for n in obs["provenance"].get("file_checksums", {}) if n.endswith(".h5")],
        "quality": obs["quality_metrics"],
        "missingness": obs["missingness_summary"],
        "uncertainty": obs["uncertainty_descriptors"],
        "checksum": obs["checksum"],
        "created_at": obs["created_at"],
        "status": obs["processing_status"],
    }
    store.put_doc("observation_lineage", oid, record, True)
    return record
