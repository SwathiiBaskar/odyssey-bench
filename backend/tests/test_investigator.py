"""Investigator contracts, safety boundaries, planning and durable execution."""

import json
import subprocess
import sys
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.investigator.contracts import Objective, ToolResult
from app.investigator import policy
from app.investigator.runtime import Runtime, TERMINAL
from app.investigator.tools import Gateway
from app.investigator.store import InvestigationStore
from app.investigator.reports import markdown
from app.long_models import LongConfig, LongCreate
from app.long_store import LongStore
from app.evidence_repository import Graph
from app.evidence_schema import N
from app.main import app


@pytest.fixture
def platform(tmp_path, monkeypatch):
    monkeypatch.setenv("NEURAL_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("NEURAL_SEED_DEMO", "0")
    LongStore().create(
        LongCreate(
            config=LongConfig(participants=2, sessions=2, regions=4, time_steps=80),
            demo_schedule=False,
            initial_sessions=2,
        )
    )
    return tmp_path


def objective(gateway, **changes):
    cat = gateway.catalog()
    o = next(o for o in cat["observations"] if o["modality"] == "fMRI")
    return Objective(
        title="Regional observation",
        scientific_question="Which regional relationships are estimable?",
        target_dataset_ids=[o["dataset_id"]],
        target_participant_ids=[o["participant_id"]],
        target_session_ids=[o["session_id"]],
        target_observation_ids=[o["observation_id"]],
        allowed_modalities=["fMRI"],
        analysis_budget=1,
        **changes,
    )


def wait(rt, rid, seconds=90):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        run = rt.store.get(rid)
        if run["status"] in TERMINAL or run["status"] == "PAUSED":
            return run
        time.sleep(0.1)
    pytest.fail("Investigation did not finish")


def test_objective_validation(platform):
    g = Gateway()
    obj = objective(g).model_dump()
    assert policy.validate_objective(obj, g.catalog()) == []
    obj["target_dataset_ids"] = ["absent"]
    assert any(i["severity"] == "error" for i in policy.validate_objective(obj, g.catalog()))
    obj = objective(g).model_dump()
    obj["target_participant_ids"] = ["wrong"]
    assert any("Session" in i["message"] for i in policy.validate_objective(obj, g.catalog()))
    obj = objective(g).model_dump()
    obj["spatial_scope"] = ["unknown"]
    assert any("Spatial" in i["message"] for i in policy.validate_objective(obj, g.catalog()))
    obj = objective(g).model_dump()
    obj["investigation_constraints"] = ["unimplemented"]
    assert any(i["severity"] == "error" for i in policy.validate_objective(obj, g.catalog()))
    with pytest.raises(ValidationError):
        Objective(title="Test", scientific_question="A question", allowed_modalities=["MEG"])
    assert Objective(title="Test", scientific_question="A question").analysis_budget == 8


@pytest.mark.parametrize(
    "tool,payload",
    [
        ("get_hidden_structure", {"id": "x"}),
        ("latent_truth", {"id": "x"}),
        ("read_file", {"id": "../ground_truth"}),
        ("fetch_observation", {"id": "../../worlds"}),
        ("get_observation_metadata", {"id": "x", "path": "ground_truth"}),
        ("query_evidence_graph", {"node_type": "SIMULATION_EVENT"}),
        ("query_evidence_graph", {"node_type": "INTERVENTION"}),
        ("get_analysis_capabilities", {"id": "ground_truth"}),
    ],
)
def test_gateway_denies_privileged_or_malformed(platform, tool, payload):
    assert Gateway().invoke(tool, payload).status == "INVALID_INPUT"


def test_permissions_and_ground_truth_isolation(platform, monkeypatch):
    g = Gateway()
    obs = g.catalog()["observations"][0]
    original = np.load

    def guarded(path, *args, **kwargs):
        assert "ground_truth" not in str(path) and "longitudinal" not in str(path)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(np, "load", guarded)
    assert g.invoke("fetch_observation", {"id": obs["observation_id"]}).status == "SUCCESS"
    assert Gateway(permissions=()).invoke("list_datasets", {}).status == "INVALID_INPUT"
    public = json.dumps(g.catalog())
    for private in ("array_key", "world_seed", "random_seed", "graph_seed", "scheduled_time", "ground_truth"):
        assert private not in public


def test_trace_filters_privileged_nodes(platform):
    graph = Graph()
    with graph.transaction() as db:
        a = graph.put_node(
            db, N.ANALYSIS_RESULT, {"kind": "test", "id": "allowed"}, "Allowed", "DERIVED_ESTIMATE"
        )
        b = graph.put_node(
            db,
            N.SIMULATION_EVENT,
            {"kind": "test", "id": "private"},
            "Private",
            "SYNTHETIC_CONFIGURATION",
            {"seed": 123, "future": "secret"},
        )
        # Simulate an untrusted legacy graph edge.
        db.execute("INSERT INTO eg_edges VALUES (?,?,?,?,?)", ("edge-private", a, b, "DEPENDS_ON", "{}"))
    result = Gateway().invoke("trace_provenance", {"id": a})
    assert result.status == "SUCCESS"
    assert b not in json.dumps(result.data) and "secret" not in json.dumps(result.data)
    assert Gateway().invoke("trace_provenance", {"id": b}).status == "INVALID_INPUT"


def test_graph_dependencies_and_versions(platform):
    rt = Runtime()
    run = rt.create(objective(rt.gateway))
    policy.initialize(run)
    policy.validate_graph(run["tasks"])
    run["tasks"][0]["dependencies"] = [run["tasks"][0]["task_id"]]
    with pytest.raises(ValueError, match="cycle"):
        policy.validate_graph(run["tasks"])
    run["tasks"][0]["dependencies"] = ["unknown"]
    with pytest.raises(ValueError, match="Unknown"):
        policy.validate_graph(run["tasks"])


def test_real_loop_persistence_and_report(platform):
    rt = Runtime()
    rid = rt.create(objective(rt.gateway))["investigation_id"]
    rt.launch(rid)
    run = wait(rt, rid)
    assert run["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS"), run["warnings"]
    assert len(run["findings"]) == 1
    finding = run["findings"][0]
    assert finding["analysis_run_id"] and finding["evidence_id"]
    reopened = Runtime()
    assert reopened.store.get(rid)["findings"] == run["findings"]
    assert len(reopened.store.records(rid, "plan")) > 1
    assert reopened.store.records(rid, "memory")
    assert all(d["actual_result"] != "PENDING" for d in reopened.store.records(rid, "decision"))
    report = reopened.store.record_get(run["report_id"])
    assert report["checksum"] and finding["analysis_run_id"] in markdown(report)
    assert reopened.gateway.invoke("inspect_evidence", {"id": finding["evidence_id"]}).status == "SUCCESS"
    again = reopened.gateway.invoke(
        "register_evidence", {"id": finding["analysis_run_id"], "description": "Retry"}
    )
    assert again.data["evidence_id"] == finding["evidence_id"]


def test_limits_and_unavailable_objective(platform):
    rt = Runtime()
    obj = objective(rt.gateway).model_dump()
    obj["target_dataset_ids"] = ["missing"]
    rid = rt.create(obj)["investigation_id"]
    rt.launch(rid)
    run = wait(rt, rid)
    assert run["status"] == "BLOCKED" and not run["findings"]
    obj = objective(rt.gateway).model_dump()
    obj["maximum_steps"] = 1
    rid = rt.create(obj)["investigation_id"]
    rt.launch(rid)
    run = wait(rt, rid)
    assert run["status"] == "BLOCKED" and run["budgets"]["steps"] == 1
    assert any(t["status"] == "SKIPPED" for t in run["tasks"])
    obj["maximum_steps"] = 100
    obj["tool_budget"] = 1
    rid = rt.create(obj)["investigation_id"]
    rt.launch(rid)
    run = wait(rt, rid)
    assert run["status"] == "BLOCKED" and run["budgets"]["tool_calls"] == 1


def test_recover_paused_run_in_new_process(platform):
    rt = Runtime()
    run = rt.create(objective(rt.gateway))
    rid = run["investigation_id"]
    # Persist the same intermediate state that an abrupt shutdown leaves behind.
    run["status"] = "EXECUTING"
    policy.initialize(run)
    run["tasks"][0]["status"] = "RUNNING"
    rt.store.save(run)
    code = """
import time
from app.investigator.runtime import Runtime, TERMINAL
r=Runtime()
r.recover()
rid=__import__('sys').argv[1]
assert r.store.get(rid)['status']=='PAUSED'
r.launch(rid,resume=True)
end=time.monotonic()+90
while time.monotonic()<end:
    state=r.store.get(rid)
    if state['status'] in TERMINAL:
        print(state['status'],flush=True)
        break
    time.sleep(.1)
else:
    raise RuntimeError('timeout')
"""
    proc = subprocess.run([sys.executable, "-c", code, rid], capture_output=True, text=True, timeout=110)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() in ("COMPLETED", "COMPLETED_WITH_WARNINGS")
    assert InvestigationStore(platform).get(rid)["report_id"]
    assert rt.store.records(rid, "checkpoint")


def test_api_and_scenarios(platform):
    with TestClient(app) as client:
        assert client.get("/api/agents").status_code == 200
        caps = client.get("/api/agents/reference-investigator/capabilities").json()
        assert all(t["input_schema"] and t["output_schema"] for t in caps["tools"])
        s = client.get("/api/investigator/scenarios").json()
        assert not s["A"]["available"] and not s["B"]["available"] and s["C"]["available"]
        obj = objective(Gateway()).model_dump()
        assert client.post("/api/research-objectives/validate", json=obj).json()["valid"]
        assert client.post("/api/research-objectives", json=obj).status_code == 200
        rid = client.post("/api/investigations", json=obj).json()["investigation_id"]
        assert client.post("/api/investigations/" + rid + "/cancel").status_code == 200
        assert client.get("/api/investigations/" + rid + "/status").json()["status"] == "CANCELLED"
        assert client.post("/api/investigations/" + rid + "/resume").status_code == 409
        assert client.get("/api/memory/search").json() == []


def test_typed_tool_results_and_failure_branches(platform):
    rt = Runtime()
    run = rt.create(objective(rt.gateway))
    policy.initialize(run)
    task = {"task_type": "DISCOVER_DATASETS"}
    policy.on_result(run, task, ToolResult(status="RETRYABLE_FAILURE", error="Unavailable").model_dump())
    assert run["warnings"]
    assert run["catalog"]["datasets"] == []
    assert (
        rt.gateway.invoke("request_state_reconstruction", {"id": "missing", "config": {}}).status
        == "NOT_AVAILABLE"
    )
