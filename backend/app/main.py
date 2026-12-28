from contextlib import asynccontextmanager
import os
from fastapi import FastAPI, Depends, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from .storage import Store
from .registry import list_datasets
from .atlas import regions, children
from .models import WorldRequest, WorldConfig
from .observation_routes import router as observation_router
from .observations import ObservationStore
from .observation_jobs import recover
from .long_routes import router as long_router
from .analysis_routes import router as analysis_router
from .evidence_routes import router as evidence_router
from .investigator.routes import router as investigator_router, runtime as investigator_runtime
from .observed_sessions import refresh_observed_sessions
from .reasoning.routes import router as reasoning_router
from .active_routes import router as active_router
from .active_investigation import recover as recover_active
from .evaluation.routes import router as evaluation_router
from .benchmark.routes import router as benchmark_router
from .benchmark.runner import recover as recover_benchmarks


@asynccontextmanager
async def lifespan(app: FastAPI):
    store = Store()
    refresh_observed_sessions(store.root)
    recover(ObservationStore())
    investigator_runtime().recover()
    recover_active()
    recover_benchmarks()
    if os.environ.get("NEURAL_SEED_DEMO", "1") == "1" and not store.worlds():
        store.save_world(WorldConfig())
    yield


app = FastAPI(title="Neural World Laboratory", version="1.0.0", lifespan=lifespan)
app.include_router(long_router)
app.include_router(analysis_router)
app.include_router(evidence_router)
app.include_router(investigator_router)
app.include_router(reasoning_router)
app.include_router(active_router)
app.include_router(evaluation_router)
app.include_router(benchmark_router)
app.include_router(observation_router)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


def get_store():
    return Store()


def require_world(store: Store, wid: str):
    world = store.get_world(wid)
    if world is None:
        raise HTTPException(404, "World not found")
    return world


@app.get("/api/health")
def health():
    return {"status": "ok", "version": "1.0.0"}


@app.get("/api/datasets")
def datasets(store: Store = Depends(get_store)):
    result = {d.dataset_id: d.model_dump(mode="json") for d in list_datasets()}
    for doc in store.imports():
        result[doc["dataset"]["dataset_id"]] = doc["dataset"]
    return list(result.values())


@app.get("/api/datasets/{dataset_id}")
def dataset(dataset_id: str, store: Store = Depends(get_store)):
    for item in datasets(store):
        if item["dataset_id"] == dataset_id:
            return {
                **item,
                "files": next(
                    (d["files"] for d in store.imports() if d["dataset"]["dataset_id"] == dataset_id), []
                ),
            }
    raise HTTPException(404, "Dataset not found")


@app.get("/api/cohorts")
def cohorts(store: Store = Depends(get_store)):
    return store.cohorts()


@app.get("/api/participants")
def participants(store: Store = Depends(get_store)):
    return store.participants()


def find_participant(pid: str, store: Store):
    for p in store.participants():
        if p["participant_id"] == pid:
            return p
    raise HTTPException(404, "Participant not found")


@app.get("/api/participants/{participant_id}")
def participant(participant_id: str, store: Store = Depends(get_store)):
    return find_participant(participant_id, store)


@app.get("/api/participants/{participant_id}/sessions")
def sessions(participant_id: str, store: Store = Depends(get_store)):
    return find_participant(participant_id, store)["sessions"]


@app.get("/api/atlas/regions")
def atlas_regions(hemisphere: str | None = None, network: str | None = None):
    return [
        r
        for r in regions()
        if (not hemisphere or r.hemisphere == hemisphere) and (not network or r.network == network)
    ]


@app.get("/api/atlas/tree")
def atlas_tree(parent_id: str | None = None):
    return children(parent_id)


@app.get("/api/atlas/regions/{region_id}")
def atlas_region(region_id: str):
    for r in regions():
        if r.region_id == region_id:
            return r
    raise HTTPException(404, "Region not found")


@app.post("/api/worlds/generate")
def generate_world(request: WorldRequest, store: Store = Depends(get_store)):
    return store.save_world(request.config)


@app.get("/api/worlds")
def worlds(store: Store = Depends(get_store)):
    return store.worlds()


@app.get("/api/worlds/{world_id}")
def world(world_id: str, store: Store = Depends(get_store)):
    return require_world(store, world_id)


def inspect_array(store: Store, wid: str, participant: int, session: int, kind: str):
    w = require_world(store, wid)
    if participant > w["config"]["participants"] or session > w["config"]["sessions"]:
        raise HTTPException(422, "Participant or session index outside this world")
    if w.get("longitudinal"):
        from .long_store import LongStore

        long = LongStore(store.root)
        state = long.require(wid)
        if session * w["config"]["time_steps"] > state["clock"]:
            raise HTTPException(409, "Session has not completed")
        values = long.truth_array(wid, participant, session, kind)
    else:
        values = store.array(wid, participant, session, kind)
    return {
        "origin": "SYNTHETIC",
        "visibility": "simulator_inspection",
        "region_ids": w["region_ids"],
        "participant": participant,
        "session": session,
        "values": values,
    }


@app.get("/api/worlds/{world_id}/structure")
def structure(
    world_id: str,
    participant: int = Query(1, ge=1),
    session: int = Query(1, ge=1),
    store: Store = Depends(get_store),
):
    return inspect_array(store, world_id, participant, session, "structure")


@app.get("/api/worlds/{world_id}/effective-connectivity")
def effective(
    world_id: str,
    participant: int = Query(1, ge=1),
    session: int = Query(1, ge=1),
    store: Store = Depends(get_store),
):
    return inspect_array(store, world_id, participant, session, "effective")


@app.get("/api/worlds/{world_id}/latent-activity")
def activity(
    world_id: str,
    participant: int = Query(1, ge=1),
    session: int = Query(1, ge=1),
    store: Store = Depends(get_store),
):
    return inspect_array(store, world_id, participant, session, "activity")
