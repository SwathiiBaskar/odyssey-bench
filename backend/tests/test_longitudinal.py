import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.atlas import regions
from app.long_models import LongConfig, EventRequest
from app.long_engine import simulate, array_hash, participant_id, key
from app.long_store import LongStore, make_event


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("NEURAL_DATA_DIR", str(tmp_path))
    store = LongStore()
    from app.long_models import LongCreate

    cfg = LongConfig(participants=2, sessions=3, regions=4, time_steps=16)
    doc = store.create(LongCreate(config=cfg, demo_schedule=False, initial_sessions=0))
    return store, doc, cfg


def event(doc, typ, tick=0, **params):
    return make_event(
        doc,
        EventRequest(
            event_type=typ,
            target_id=participant_id(doc["world_id"], 0),
            scheduled_time=tick,
            parameters=params,
        ),
    )


def test_replay_variation_and_stability(world):
    store, doc, cfg = world
    wid = doc["world_id"]
    doc = store.advance(wid, 48)
    assert store.replay(wid)["matches"]
    meta, truth, signals = simulate(wid, cfg, [], 48)
    _, repeat, _ = simulate(wid, cfg, [], 48)
    assert array_hash(truth) == array_hash(repeat)
    assert not np.array_equal(truth[key(0, 0, "structure")], truth[key(1, 0, "structure")])
    assert not np.array_equal(truth[key(0, 0, "effective")], truth[key(0, 1, "effective")])
    for name, a in truth.items():
        if "effective" in name:
            assert np.max(np.abs(np.linalg.eigvals(a))) < 1
    other = cfg.model_copy(update={"seed": cfg.seed + 1})
    assert array_hash(simulate(wid, other, [], 48)[1]) != array_hash(truth)
    assert len(meta["sessions"]) == 6 and signals


def test_technical_change_preserves_truth_and_records_versions(world):
    _, doc, cfg = world
    wid = doc["world_id"]
    e = event(doc, "gain_change", 16, modality="fMRI", value=1.5)
    _, base, base_obs = simulate(wid, cfg, [], 48)
    meta, truth, obs = simulate(wid, cfg, [e], 48)
    assert array_hash(base) == array_hash(truth)
    assert not np.array_equal(base_obs[key(0, 1, "fMRI")], obs[key(0, 1, "fMRI")])
    change = meta["acquisition_history"][0]
    assert change["old"]["version"] == 1 and change["new"]["version"] == 2
    assert change["event_id"] == e["event_id"]


def test_temporary_persistent_and_conflict_order(world):
    _, doc, cfg = world
    wid = doc["world_id"]
    region = [regions()[0].region_id]
    temp = event(doc, "temporary_perturbation", 2, region_ids=region, duration=3)
    persistent = event(doc, "persistent_dynamics", 8, region_ids=region, magnitude=0.1)
    meta, truth, _ = simulate(wid, cfg, [temp, persistent], 16)
    _, baseline, _ = simulate(wid, cfg, [], 16)
    a = truth[key(0, 0, "activity")]
    b = baseline[key(0, 0, "activity")]
    assert np.array_equal(a[:, :2], b[:, :2])
    assert not np.array_equal(a[:, 2:5], b[:, 2:5])
    assert not np.array_equal(truth[key(0, 0, "effective")], baseline[key(0, 0, "effective")])
    e2 = event(doc, "gain_change", 1, modality="fMRI", value=2)
    e3 = event(doc, "gain_change", 1, modality="fMRI", value=3)
    e3["event_priority"] = 60
    m, _, _ = simulate(wid, cfg, [e3, e2], 16)
    assert m["history"][-1]["result"]["ordered_after_conflicts"] == [e2["event_id"]]
    assert m["acquisition_history"][-1]["new"]["gain"] == 3
    assert meta["event_results"][temp["event_id"]]["status"] == "executed"


def test_missingness_dropout_and_integrity(world):
    _, doc, cfg = world
    wid = doc["world_id"]
    es = [
        event(doc, "missing_session", 16),
        event(doc, "participant_dropout", 33),
        event(doc, "missing_segment", 3, modality="EEG", duration=3),
    ]
    meta, _, obs = simulate(wid, cfg, es, 48)
    sessions = [s for s in meta["sessions"] if s["participant_id"] == participant_id(wid, 0)]
    assert sessions[1]["status"] == "missing" and sessions[2]["status"] == "dropout"
    assert np.isfinite(obs[key(0, 0, "fMRI")]).all()
    assert np.isnan(obs[key(0, 1, "fMRI")]).all()
    assert np.isnan(obs[key(0, 0, "EEG")][3:6]).all()
    assert meta["participants"][0]["withdrawn"]
    for mechanism in ("MCAR", "MAR", "MNAR"):
        c = cfg.model_copy(update={"dropout_probability": 1, "missingness": mechanism})
        m, _, _ = simulate(wid, c, [], 16)
        assert not m["observations"]
        assert all(r["mechanism"] == mechanism for r in m["missingness_history"])
        assert len(m["missingness_history"]) == 4


def test_failures_and_budgets(world):
    _, doc, cfg = world
    wid = doc["world_id"]
    failure = event(doc, "timeout", 1, recoverable=False)
    child = event(doc, "gain_change", 2, value=2)
    child["depends_on"] = failure["event_id"]
    m, _, _ = simulate(wid, cfg, [failure, child], 16)
    assert m["event_results"][failure["event_id"]]["status"] == "failed"
    assert m["event_results"][child["event_id"]]["reason"] == "Dependency did not execute"
    assert m["budgets"]["tools"]["used"] == 1
    c = cfg.model_copy(update={"budgets": cfg.budgets.model_copy(update={"acquisition": 0})})
    m, _, _ = simulate(wid, c, [], 16)
    assert not m["observations"] and any(r["deficit"] for r in m["resources"])


def test_api_intervention_and_validation(world):
    store, doc, _ = world
    from app.main import app

    client = TestClient(app)
    wid = doc["world_id"]
    region = regions()[0].region_id
    assert (
        client.post(
            f"/api/worlds/{wid}/events",
            json={
                "event_type": "gain_change",
                "target_id": participant_id(wid, 0),
                "parameters": {"value": -1},
            },
        ).status_code
        == 422
    )
    response = client.post(
        f"/api/worlds/{wid}/interventions",
        json={
            "target_id": participant_id(wid, 0),
            "region_ids": [region],
            "onset": 2,
            "duration": 3,
            "magnitude": 0.5,
        },
    )
    assert response.status_code == 201, response.text
    cid = response.json()["comparison"]["comparison_id"]
    branches = client.get(f"/api/worlds/{wid}/counterfactual-comparisons/{cid}").json()["branches"]
    assert branches["baseline"] == branches["control"]
    assert branches["baseline"] != branches["intervention"]
    assert client.post(f"/api/worlds/{wid}/advance", json={"ticks": 16}).status_code == 200
    assert client.post(f"/api/worlds/{wid}/replay").json()["matches"]
    assert (
        client.post(
            f"/api/worlds/{wid}/events",
            json={"event_type": "timeout", "target_id": participant_id(wid, 0), "scheduled_time": 1},
        ).status_code
        == 422
    )
    assert store.snapshot(wid)["clock"] == 16


def test_non_target_and_zero_controls(world):
    _, doc, _ = world
    from app.main import app

    client = TestClient(app)
    wid = doc["world_id"]
    ids = [r.region_id for r in regions()[:4]]
    body = {
        "target_id": participant_id(wid, 0),
        "region_ids": ids[:1],
        "control_region_ids": ids[1:2],
        "onset": 2,
        "duration": 3,
        "mechanism": "connectivity",
        "control": "non_target",
    }
    response = client.post(f"/api/worlds/{wid}/interventions", json=body)
    assert response.status_code == 201, response.text
    cid = response.json()["comparison"]["comparison_id"]
    branches = client.get(f"/api/worlds/{wid}/counterfactual-comparisons/{cid}").json()["branches"]
    assert branches["baseline"] != branches["intervention"]
    assert branches["baseline"] != branches["control"]
    body["control_region_ids"] = ids[:1]
    assert client.post(f"/api/worlds/{wid}/interventions", json=body).status_code == 422
    body["control"] = "zero"
    response = client.post(f"/api/worlds/{wid}/interventions", json=body)
    cid = response.json()["comparison"]["comparison_id"]
    branches = client.get(f"/api/worlds/{wid}/counterfactual-comparisons/{cid}").json()["branches"]
    assert branches["baseline"] == branches["control"]


def test_partial_tool_result_and_modality_disable(world):
    _, doc, cfg = world
    wid = doc["world_id"]
    partial = event(doc, "partial_tool_result", 3, modality="EEG", duration=2, missingness_mechanism="MAR")
    disable = event(doc, "modality_change", 16, modality="fMRI", value=0)
    meta, _, obs = simulate(wid, cfg, [partial, disable], 32)
    assert meta["event_results"][partial["event_id"]]["status"] == "partial"
    assert np.isnan(obs[key(0, 0, "EEG")][3:5]).all()
    assert np.isnan(obs[key(0, 1, "fMRI")]).all()
    assert any(r["mechanism"] == "MAR" for r in meta["missingness_history"])


def test_directed_connectivity_change_preserves_structure(world):
    _, doc, cfg = world
    wid = doc["world_id"]
    ids = [r.region_id for r in regions()[:4]]
    change = event(doc, "connectivity_change", 2, region_ids=ids[:1], source_region_ids=ids[1:2])
    _, base, _ = simulate(wid, cfg, [], 16)
    _, changed, _ = simulate(wid, cfg, [change], 16)
    np.testing.assert_array_equal(base[key(0, 0, "structure")], changed[key(0, 0, "structure")])
    assert changed[key(0, 0, "effective")][0, 1] != base[key(0, 0, "effective")][0, 1]
