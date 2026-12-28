"""Persistent scientific evidence graph regression and API tests."""

import json
import pytest
from fastapi.testclient import TestClient
from app.evidence_repository import Graph, GraphError, Conflict, stable
from app.evidence_schema import (
    N,
    Relation as R,
    KnowledgeInput,
    EvidenceInput,
    Revision,
    StatusChange,
    Correction,
    ExecuteCorrection,
    Reason,
)
from app.evidence_knowledge import create_knowledge, revise, register_evidence, change_status
from app.evidence_invalidation import preview, execute, resolve_queue


@pytest.fixture
def chain(tmp_path):
    g = Graph(tmp_path)
    with g.transaction() as db:

        def node(t, key):
            return g.put_node(db, t, {"kind": "test", "id": key}, key, "SYNTHETIC_OBSERVATION")

        dataset = node(N.DATASET, "dataset")
        file = node(N.SOURCE_FILE, "file")
        obs = node(N.OBSERVATION, "observation")
        ver = node(N.OBSERVATION_VERSION, "version")
        run = node(N.ANALYSIS_RUN, "run")
        result = node(N.ANALYSIS_RESULT, "result")
        other = node(N.OBSERVATION_VERSION, "unrelated")
        for a, b, r in [
            (file, dataset, R.HAS_SOURCE),
            (obs, file, R.HAS_SOURCE),
            (ver, obs, R.DERIVED_FROM),
            (run, ver, R.DEPENDS_ON),
            (result, run, R.GENERATED_BY),
            (result, run, R.DEPENDS_ON),
        ]:
            g.edge(db, a, b, r, "Fixture lineage")
    return g, ver, result, other


def knowledge(g, kind=N.HYPOTHESIS):
    return create_knowledge(g, kind, KnowledgeInput(label="Test", text="A scoped statement"))


def evidence(g, source, typ="DERIVED"):
    return register_evidence(
        g, EvidenceInput(source_node_id=source, evidence_type=typ, description="Estimate")
    )


def test_version_history_and_optimistic_concurrency(chain):
    g, _, _, _ = chain
    h = knowledge(g)
    new = revise(
        g,
        h["node_id"],
        Revision(
            expected_version=h["current"]["node_id"],
            content=KnowledgeInput(label="Revised", text="Narrow statement"),
            reason="Narrow scope",
        ),
    )
    assert new["version"] == "2"
    with g.transaction() as db:
        assert g.node(db, h["current"]["node_id"])["status"] == "SUPERSEDED"
    with pytest.raises(Conflict):
        revise(
            g,
            h["node_id"],
            Revision(
                expected_version=h["current"]["node_id"],
                content=KnowledgeInput(label="Stale", text="Stale edit"),
                reason="Old version",
            ),
        )
    reopened = Graph(g.root)
    with reopened.transaction() as db:
        assert db.execute("SELECT count(*) FROM eg_audit").fetchone()[0] > 0
        assert g.node(db, new["node_id"])["metadata"]["revision_reason"] == "Narrow scope"


def test_typed_edges_cycles_and_stable_ids(chain):
    g, ver, result, _ = chain
    with g.transaction() as db:
        assert stable("eg", N.DATASET, {"id": "x"}) == stable("eg", N.DATASET, {"id": "x"})
        with pytest.raises(GraphError):
            g.edge(db, ver, result, R.SUPPORTS, "Invalid")
        with pytest.raises(GraphError):
            g.edge(db, ver, result, R.DEPENDS_ON, "Cycle")


def test_manual_status_and_conflicting_evidence(chain):
    g, _, result, _ = chain
    h = knowledge(g)
    e1 = evidence(g, result)
    e2 = evidence(g, result)
    with g.transaction() as db:
        g.edge(db, e1["node_id"], h["current"]["node_id"], R.SUPPORTS, "Support", "HUMAN")
        g.edge(db, e2["node_id"], h["current"]["node_id"], R.CONTRADICTS, "Conflict", "HUMAN")
    for status in ("OPEN", "UNDER_REVIEW", "CONTRADICTED"):
        v = change_status(
            g,
            h["node_id"],
            StatusChange(status=status, expected_version=h["current"]["node_id"], reason="Review"),
        )
        assert v["status"] == status
    with pytest.raises(GraphError):
        change_status(
            g, h["node_id"], StatusChange(status="SUPPORTED", expected_version=v["node_id"], reason="Skip")
        )


def test_evidence_validation_and_revision(chain):
    g, ver, result, _ = chain
    with pytest.raises(GraphError):
        evidence(g, ver)
    e = evidence(g, result)
    with pytest.raises(GraphError):
        register_evidence(
            g,
            EvidenceInput(
                source_node_id=result,
                evidence_type="DERIVED",
                description="Population claim",
                population_scope="COHORT",
            ),
        )
    e2 = register_evidence(
        g,
        EvidenceInput(
            source_node_id=result,
            evidence_type="DERIVED",
            description="Revised",
            supersedes=e["node_id"],
            reason="Correct interpretation",
        ),
    )
    assert e2["version"] == "2"


def test_cascade_preview_execute_persistence_and_idempotence(chain):
    g, ver, result, other = chain
    e = evidence(g, result)
    h = knowledge(g)
    c = knowledge(g, N.CLAIM)
    with g.transaction() as db:
        g.edge(db, e["node_id"], h["current"]["node_id"], R.CONTRADICTS, "Conflict")
        g.edge(db, e["node_id"], c["current"]["node_id"], R.SUPPORTS, "Support")
    req = Correction(node_id=ver, reason="QC review", correction="Annotation corrected")
    plan = preview(g, req)
    affected = {x["node_id"] for x in plan["affected"]}
    assert {result, e["node_id"], h["current"]["node_id"], c["current"]["node_id"]} <= affected
    assert other not in affected
    with pytest.raises(Conflict):
        execute(g, ExecuteCorrection(**req.model_dump(), preview_token="wrong"))
    operation = ExecuteCorrection(**req.model_dump(), preview_token=plan["preview_token"])
    out = execute(g, operation)
    assert execute(g, operation) == out
    assert len(out["queue"]) == 2
    reopened = Graph(g.root)
    with reopened.transaction() as db:
        assert g.node(db, ver)["status"] == "SUPERSEDED"
        assert g.node(db, result)["status"] == "STALE"
        assert g.node(db, h["current"]["node_id"])["status"] == "REQUIRES_REASSESSMENT"
        assert g.node(db, other)["status"] == "ACTIVE"
        assert g.node(db, out["replacement"])["metadata"]["correction_kind"] == "metadata_annotation"
    q = resolve_queue(reopened, out["queue"][0]["queue_id"], Reason(reason="Reviewed source"))
    assert q["status"] == "REVIEWED"
    with pytest.raises(Conflict):
        resolve_queue(reopened, q["queue_id"], Reason(reason="Again"))


def test_preview_detects_changed_dependencies(chain):
    g, ver, result, _ = chain
    req = Correction(node_id=ver, reason="Review", correction="Correct metadata")
    plan = preview(g, req)
    evidence(g, result)
    with pytest.raises(Conflict):
        execute(g, ExecuteCorrection(**req.model_dump(), preview_token=plan["preview_token"]))


def test_api_graph_and_trace(chain, monkeypatch):
    g, ver, result, _ = chain
    monkeypatch.setenv("NEURAL_DATA_DIR", str(g.root))
    from app.main import app

    client = TestClient(app)
    h = client.post("/api/hypotheses", json={"label": "API", "text": "Test statement"})
    assert h.status_code == 200, h.text
    e = client.post(
        "/api/evidence",
        json={"source_node_id": result, "description": "Estimate", "evidence_type": "DERIVED"},
    )
    assert e.status_code == 200, e.text
    edge = client.post(
        "/api/evidence-graph/link-evidence",
        json={
            "source": e.json()["node_id"],
            "target": h.json()["node_id"],
            "relation": "SUPPORTS",
            "reason": "Review",
        },
    )
    assert edge.status_code == 200, edge.text
    trace = client.get("/api/evidence-graph/trace/" + h.json()["current"]["node_id"]).json()
    assert ver in {n["node_id"] for n in trace["nodes"]}
    assert client.get("/api/evidence/" + e.json()["node_id"] + "/independence").status_code == 200
    assert client.get("/api/evidence-graph/audit").status_code == 200
    assert (
        client.post(
            "/api/evidence-graph/link-evidence",
            json={"source": result, "target": ver, "relation": "SUPPORTS", "reason": "Invalid"},
        ).status_code
        == 422
    )


def test_demo_real_artifacts_and_isolation(tmp_path, monkeypatch):
    monkeypatch.setenv("NEURAL_DATA_DIR", str(tmp_path))
    from app.evidence_demo import run_demo

    d = run_demo()
    assert run_demo() == d
    assert len(d["analysis_runs"]) == 4
    g = Graph()
    with g.transaction() as db:
        for eid in d["evidence"]:
            ev = g.node(db, eid)
            assert len(ev["metadata"]["analysis_run_ids"]) == 2
            assert len(ev["metadata"]["scope"]["session_ids"]) == 2
        docs = [json.loads(r[0]) for r in db.execute("SELECT doc FROM eg_nodes")]
        assert not any(n["origin"] == "GROUND_TRUTH" for n in docs)
        assert all("structural_truth" not in n["metadata"] for n in docs)
        rels = {r[0] for r in db.execute("SELECT rel FROM eg_edges")}
        assert {"SUPPORTS", "CONTRADICTS", "SUPERSEDES", "REQUIRES_REASSESSMENT"} <= rels
        assert db.execute("SELECT count(*) FROM eg_queue").fetchone()[0] >= 2


def test_atomic_correction_rolls_back_on_failure(chain, monkeypatch):
    g, ver, result, _ = chain
    ev = evidence(g, result)
    req = Correction(node_id=ver, reason="Review", correction="Annotation")
    plan = preview(g, req)
    original = g.state

    def fail(db, nid, status, reason, actor, operation_id=None):
        if nid == ev["node_id"]:
            raise RuntimeError("Injected failure")
        return original(db, nid, status, reason, actor, operation_id)

    monkeypatch.setattr(g, "state", fail)
    with pytest.raises(RuntimeError):
        execute(g, ExecuteCorrection(**req.model_dump(), preview_token=plan["preview_token"]))
    with g.transaction() as db:
        assert g.node(db, ver)["status"] == "ACTIVE"
        assert g.node(db, result)["status"] == "ACTIVE"
        assert db.execute("SELECT count(*) FROM eg_operations").fetchone()[0] == 0


def test_migration_and_scope_validation(chain):
    g, _, result, _ = chain
    Graph(g.root)
    with g.transaction() as db:
        assert db.execute("SELECT count(*) FROM eg_migrations WHERE version=1").fetchone()[0] == 1
        assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    with pytest.raises(GraphError):
        create_knowledge(g, N.HYPOTHESIS, KnowledgeInput(label="Unknown", text="Test", regions=["invalid"]))
    with pytest.raises(ValueError):
        create_knowledge(
            g, N.CLAIM, KnowledgeInput(label="Causal", text="Test", claim_type="CAUSAL_INTERPRETATION")
        )
    ev = evidence(g, result)
    h = knowledge(g)
    with g.transaction() as db:
        g.edge(db, ev["node_id"], h["current"]["node_id"], R.QUALIFIES, "Limited scope")
    assert ev["metadata"]["source_reference"]["id"] == "result"


def test_resolve_and_evidence_history(tmp_path, monkeypatch):
    monkeypatch.setenv("NEURAL_DATA_DIR", str(tmp_path))
    from app.evidence_demo import run_demo
    from app.main import app

    demo = run_demo()
    client = TestClient(app)
    ev = demo["evidence"][0]
    assert client.get("/api/evidence/" + ev + "/history").status_code == 200
    source = client.get("/api/evidence-graph/resolve/" + demo["source"])
    assert source.status_code == 200
    assert source.json()["available"] is True
    assert client.get("/api/evidence-graph/summary").status_code == 200
    assert client.get("/api/evidence-graph/reassessment-queue").json()
    assert client.get("/api/evidence-graph/resolve/" + demo["revised_version"]).json()["available"]
