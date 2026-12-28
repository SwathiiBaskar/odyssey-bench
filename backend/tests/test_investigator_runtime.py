"""Additional runtime boundary checks."""

import hashlib
import time
from dataclasses import replace

from app.investigator.contracts import Objective, ToolResult
from app.investigator.runtime import Runtime
from app.investigator.tools import Gateway
from app.evidence_repository import Graph
from app.evidence_schema import N, KnowledgeInput
from app.evidence_knowledge import create_knowledge
from app.long_models import LongConfig, LongCreate
from app.long_store import LongStore


def test_read_only_knowledge_projection(tmp_path, monkeypatch):
    monkeypatch.setenv("NEURAL_DATA_DIR", str(tmp_path))
    create_knowledge(
        Graph(), N.HYPOTHESIS, KnowledgeInput(label="Scoped observation", text="A descriptive question")
    )
    result = Gateway().invoke("query_evidence_graph", {"node_type": "HYPOTHESIS_VERSION"})
    assert result.status == "SUCCESS"
    assert result.data["items"][0]["knowledge"]["text"] == "A descriptive question"
    assert "metadata" not in result.data["items"][0]


def test_gateway_retry_timeout_and_replay(tmp_path):
    rt = Runtime(tmp_path)
    run = rt.create(Objective(title="Test run", scientific_question="What is available?"))
    task = {"task_id": "test-task", "tool_input": {}, "decision_rationale": "Test tool"}
    original = rt.gateway.registry["list_datasets"]
    calls = []

    def flaky(args, context):
        calls.append(1)
        if len(calls) == 1:
            return ToolResult(status="RETRYABLE_FAILURE", error="Temporary")
        return {"items": []}

    rt.gateway.registry["list_datasets"] = replace(original, handler=flaky)
    result, key = rt.call(run, task, "list_datasets")
    assert result.status == "SUCCESS" and len(calls) == 2
    assert rt.store.record_get(key)["attempts"] == 2

    def slow(args, context):
        time.sleep(0.1)
        return {"items": []}

    rt.gateway.registry["list_datasets"] = replace(original, handler=slow, timeout=0.02)
    task["task_id"] = "slow-task"
    assert rt.call(run, task, "list_datasets")[0].status == "TIMEOUT"
    task["task_id"] = "unsafe-task"
    rid = run["investigation_id"]
    key = (
        "call-"
        + hashlib.sha256((rid + task["task_id"] + "record_investigation_note").encode()).hexdigest()[:32]
    )
    rt.store.record(rid, "tool_call", {"status": "RUNNING"}, key=key)
    result, _ = rt.call(run, task, "record_investigation_note")
    assert result.status == "NON_RETRYABLE_FAILURE"


def test_only_elapsed_session_manifests_are_visible(tmp_path, monkeypatch):
    monkeypatch.setenv("NEURAL_DATA_DIR", str(tmp_path))
    store = LongStore()
    world = store.create(
        LongCreate(
            config=LongConfig(seed=62406, participants=2, sessions=3, regions=4, time_steps=80),
            demo_schedule=True,
            initial_sessions=2,
        )
    )
    gateway = Gateway()
    before = [s for s in gateway.catalog()["sessions"] if s.get("dataset_id") == world["world_id"]]
    assert len(before) == 4 and all(s["session_number"] <= 2 for s in before)
    store.advance(world["world_id"], 80)
    after = [s for s in gateway.catalog()["sessions"] if s.get("dataset_id") == world["world_id"]]
    assert len(after) == 6
    assert any(s["quality_status"] == "missing" for s in after)
    assert all("event_ids" not in s and "seed" not in s for s in after)
