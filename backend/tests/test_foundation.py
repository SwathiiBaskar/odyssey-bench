import numpy as np
import pytest
from fastapi.testclient import TestClient
from app.models import WorldConfig
from app.world import generate, world_id
from app.main import app
from app.bids import inspect_bids, checksum

def test_world_reproducibility_and_science():
    cfg = WorldConfig(seed=19, participants=3, sessions=2, regions=12, time_steps=32)
    m, a = generate(cfg)
    m2, a2 = generate(cfg)
    assert m == m2
    for key in a:
        np.testing.assert_array_equal(a[key], a2[key])
    s = a["p01_s01_structure"]
    np.testing.assert_array_equal(s, s.T)
    assert np.all(np.diag(s) == 0)
    np.testing.assert_array_equal(s, a["p01_s02_structure"])
    for p in range(1, 4):
        for t in range(1, 3):
            key = f"p{p:02}_s{t:02}"
            effective = a[key+"_effective"]
            assert np.max(np.abs(np.linalg.eigvals(effective))) <= 0.85000001
            assert not np.allclose(effective, effective.T)
            assert a[key+"_activity"].shape == (12,32)
            assert np.isfinite(a[key+"_activity"]).all()
    assert not np.array_equal(a["p01_s01_effective"],a["p02_s01_effective"])
    other, b = generate(cfg.model_copy(update={"seed":20}))
    assert other["world_id"] != m["world_id"]
    assert not np.array_equal(s,b["p01_s01_structure"])
    assert world_id(cfg) == m["world_id"]

def test_api_and_persistence(tmp_path, monkeypatch):
    monkeypatch.setenv("NEURAL_DATA_DIR", str(tmp_path))
    client = TestClient(app)
    for endpoint in ["/health","/datasets","/cohorts","/participants","/atlas/regions","/worlds"]:
        assert client.get("/api"+endpoint).status_code == 200
    config = {"seed":7,"participants":2,"sessions":2,"regions":8,"time_steps":24}
    r = client.post("/api/worlds/generate", json={"config":config})
    assert r.status_code == 200
    w = r.json()
    wid = w["world_id"]
    assert client.post("/api/worlds/generate",json={"config":config}).json() == w
    assert client.get("/api/worlds/"+wid).json() == w
    for kind in ["structure","effective-connectivity","latent-activity"]:
        result = client.get("/api/worlds/"+wid+"/"+kind+"?participant=2&session=2")
        assert result.status_code == 200
        assert result.json()["visibility"] == "simulator_inspection"
        assert client.get("/api/worlds/"+wid+"/"+kind+"?participant=3").status_code == 422
    p = w["participants"][0]
    assert p["origin"] == "SYNTHETIC"
    assert client.get("/api/participants/"+p["participant_id"]+"/sessions").json() == p["sessions"]
    assert client.get("/api/datasets/ds002422").json()["licence"] == "CC0"
    assert client.get("/api/atlas/regions/S100-001").json()["hemisphere"] == "L"
    assert client.get("/api/atlas/tree",params={"parent_id":"hemisphere:L"}).status_code == 200
    assert client.get("/api/atlas/tree",params={"parent_id":"group:LH:Vis"}).json()[0]["id"] == "S100-001"
    assert client.get("/api/worlds/missing").status_code == 404
    assert client.post("/api/worlds/generate",json={"config":{"regions":0}}).status_code == 422
    assert client.get("/api/participants/missing").status_code == 404
    assert client.get("/api/agent/observations").status_code == 404
    assert (tmp_path/"ground_truth"/(wid+".npz")).exists()

def test_bids_provenance(tmp_path):
    import json
    (tmp_path/"dataset_description.json").write_text(json.dumps({"Name":"Test","License":"CC0","BIDSVersion":"1.9.0"}))
    (tmp_path/"participants.tsv").write_text("participant_id\tgroup\nsub-01\tA\n")
    folder = tmp_path/"sub-01"/"ses-02"/"func"
    folder.mkdir(parents=True)
    (folder/"sub-01_ses-02_task-rest_bold.nii.gz").write_bytes(b"fixture")
    d,c,p,files = inspect_bids(tmp_path,"test")
    assert d.dataset_origin == "REAL_SOURCE"
    assert d.checksum == checksum(tmp_path/"dataset_description.json")
    assert p[0].source_participant_id == "sub-01"
    assert p[0].sessions[0].participant_id == "test:sub-01"
    assert p[0].sessions[0].origin == "REAL_SOURCE"
    assert c.participant_ids == ["test:sub-01"]
    assert files[0]["modality"] == "BOLD"

def test_atlas_hierarchy():
    from app.atlas import regions
    rows = regions()
    assert len({r.region_id for r in rows}) == len(rows)
    for r in rows:
        assert r.coordinates is not None
        assert r.parent_region_id.endswith(":"+r.network)
        assert r.hemisphere in ("L","R")
    with pytest.raises(ValueError):
        WorldConfig(regions=0)

