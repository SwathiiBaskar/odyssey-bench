"""Reasoning rules and persisted investigator integration."""

import time
from dataclasses import replace
import pytest
from app.reasoning.contracts import Prediction, ReasoningPolicy, BayesianRequest
from app.reasoning.service import (
    assess,
    dependence,
    choose_pair,
    generate,
    get_set,
    reassess,
    compare,
    evaluate,
    bayesian_estimate,
)
from app.reasoning.scenarios import candidates, prepare
from app.investigator.runtime import Runtime, TERMINAL
from app.evidence_repository import Graph, Conflict, GraphError
from app.evidence_invalidation import preview, execute
from app.evidence_schema import Correction, ExecuteCorrection
from app.investigator.contracts import ToolResult


def sample(value=0.4):
    return {
        "observation_id": "obs-a",
        "evidence_id": "ev-a",
        "evidence_version": "1",
        "participant_id": "p",
        "session_id": "s1",
        "dataset_id": "d",
        "modality": "fMRI",
        "quality": {
            "valid_fraction": 1,
            "unusable_nodes": [],
            "nodes": [{"id": "a", "valid_samples": 80}, {"id": "b", "valid_samples": 80}],
        },
        "ancestry": {"observations": ["o1"], "files": ["f1"], "sessions": ["s1"], "runs": ["r1"]},
    }


def prediction(value):
    return Prediction(
        prediction_id="p",
        hypothesis_id="h",
        hypothesis_version_id="v",
        variable="a/b",
        direction="positive",
        observation_ids=["obs-a"],
        modality="fMRI",
        expected_observation="positive",
        falsification_condition="negative",
        assumption="compatible",
        status="CONFIRMED",
        actual=[{"value": value, "low": -0.1, "high": 0.7}],
    )


@pytest.mark.parametrize("value,expected", [(0.4, "SUPPORTS"), (-0.4, "CONTRADICTS"), (0, "INDETERMINATE")])
def test_directional_assessment(value, expected):
    h = {
        "id": "h",
        "version": "v",
        "hypothesis_type": "DIRECTIONAL_ESTIMATE",
        "pair": ["a", "b"],
        "direction": "positive",
    }
    result = assess(h, sample(), prediction(value))
    assert result.relationship == expected
    assert result.statistical_support["interval_available"]
    assert assess(h, sample(), prediction(value), relevant=False).relationship == "IRRELEVANT"


def test_quality_and_missing_samples_do_not_contradict():
    h = {"id": "h", "version": "v", "hypothesis_type": "DIRECTIONAL_ESTIMATE", "pair": ["a", "b"]}
    s = sample()
    s["quality"]["valid_fraction"] = 0.2
    assert assess(h, s, prediction(-0.4)).relationship == "INDETERMINATE"
    assert (
        assess(h, s, prediction(-0.4), policy=ReasoningPolicy(minimum_valid_fraction=0.1)).relationship
        == "CONTRADICTS"
    )
    s["quality"]["nodes"] = []
    assert assess(h, s, prediction(-0.4)).relationship == "INDETERMINATE"


def test_dependence_uses_sources_not_analysis_ids():
    a = sample()
    b = {**a, "observation_id": "other", "session_id": "s2", "ancestry": {**a["ancestry"], "runs": ["r2"]}}
    assert dependence(a, b)["classification"] == "DIRECTLY_DEPENDENT"
    b["ancestry"] = {"observations": ["o2"], "files": ["f2"], "sessions": ["s2"], "runs": ["r2"]}
    assert dependence(a, b)["classification"] == "PARTIALLY_DEPENDENT"
    b.update(participant_id="p2", dataset_id="d2")
    assert dependence(a, b)["classification"] == "POTENTIALLY_INDEPENDENT"
    b["ancestry"] = {}
    assert dependence(a, b)["classification"] == "INDEPENDENCE_NOT_ESTABLISHED"


def test_pair_selection_uses_actual_values():
    a = {"pairs": [{"nodes": ["a", "b"], "value": 0.4}, {"nodes": ["a", "c"], "value": 0.1}]}
    b = {"pairs": [{"nodes": ["a", "b"], "value": 0.3}, {"nodes": ["a", "c"], "value": -0.2}]}
    pair, values = choose_pair([a, b])
    assert pair == ("a", "c") and values[1]["value"] == -0.2


def test_empty_evidence_produces_abstention(tmp_path, monkeypatch):
    monkeypatch.setenv("NEURAL_DATA_DIR", str(tmp_path))
    rt = Runtime()
    run = rt.create({"title": "Empty scope", "scientific_question": "What is estimable?"})
    result = generate(run)
    assert not any(r["kind"] == "hypothesis" for r in result["records"])
    assert (
        next(r for r in result["records"] if r["kind"] == "comparison")["outcome"] == "INSUFFICIENT_EVIDENCE"
    )
    assert any(r["kind"] == "abstention" for r in result["records"])


def test_recoverable_tool_failure_in_real_investigation(tmp_path, monkeypatch):
    monkeypatch.setenv("NEURAL_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("NEURAL_SEED_DEMO", "0")
    rt = Runtime()
    prepare(rt.gateway, tmp_path)
    objective = candidates(rt.gateway, rt.store)["C"]["objective"]
    original = rt.gateway.registry["inspect_quality"]
    calls = []

    def fail_once(args, context):
        calls.append(args.id)
        if len(calls) == 1:
            return ToolResult(status="RETRYABLE_FAILURE", error="Injected transient read failure")
        return original.handler(args, context)

    rt.gateway.registry["inspect_quality"] = replace(original, handler=fail_once)
    rid = rt.create(objective)["investigation_id"]
    rt.launch(rid)
    end = time.monotonic() + 120
    while time.monotonic() < end:
        run = rt.store.get(rid)
        if run["status"] in TERMINAL:
            break
        time.sleep(0.1)
    assert run["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS"), run.get("stop_reason")
    assert run["findings"] and run["reasoning"]["set_id"]
    assert any(
        c["tool_id"] == "inspect_quality" and c["attempts"] == 2 for c in rt.store.records(rid, "tool_call")
    )


def test_persisted_reasoning_revision_and_invalidation(tmp_path, monkeypatch):
    monkeypatch.setenv("NEURAL_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("NEURAL_SEED_DEMO", "0")
    rt = Runtime()
    prepare(rt.gateway, tmp_path)
    objective = candidates(rt.gateway, rt.store)["C"]["objective"]
    rid = rt.create(objective)["investigation_id"]
    rt.launch(rid)
    end = time.monotonic() + 120
    while time.monotonic() < end:
        run = rt.store.get(rid)
        if run["status"] in TERMINAL:
            break
        time.sleep(0.1)
    assert run["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS"), run.get("stop_reason")
    sid = run["reasoning"]["set_id"]
    result = get_set(sid)
    rows = result["records"]
    assert any(r["kind"] == "abstention" for r in rows)
    assert any(r["kind"] == "dependence" for r in rows)
    revisions = [r for r in rows if r["kind"] == "revision"]
    assert revisions, "Controlled observations should contain a sign reversal"
    assert generate(run)["set_id"] == sid
    revision = revisions[0]
    g = Graph()
    with g.transaction() as db:
        assert g.node(db, revision["previous_version"])["status"] == "SUPERSEDED"
        assert g.node(db, revision["new_version"])["status"] == "UNDER_REVIEW"
    assert compare(sid)["posterior"] is None
    current_assessment = next(
        r for r in rows if r["kind"] == "assessment" and r["hypothesis_version_id"] == revision["new_version"]
    )
    posterior = bayesian_estimate(
        BayesianRequest(
            set_id=sid,
            hypothesis_id=revision["hypothesis_id"],
            evidence_id=current_assessment["evidence_id"],
            likelihood_model="normal_bootstrap_approximation",
            prior_mean=0,
            prior_sd=0.3,
            sensitivity_prior_sd=0.6,
            assumptions_acknowledged=True,
        )
    )
    assert 0 <= posterior["posterior"]["probability_parameter_positive"] <= 1
    assert posterior["calibration"] == "Unavailable"
    assessment = next(r for r in rows if r["kind"] == "assessment")
    assert evaluate(sid, assessment["hypothesis_id"], assessment["evidence_id"])
    evidence = revision["trigger_evidence"][0]
    req = Correction(
        node_id=evidence, correction="Source quality correction", reason="Test invalidation", actor="SYSTEM"
    )
    plan = preview(g, req)
    execute(g, ExecuteCorrection(**req.model_dump(), preview_token=plan["preview_token"]))
    assert get_set(sid)["freshness"]["status"] == "REQUIRES_REASSESSMENT"
    with pytest.raises(Conflict):
        evaluate(
            sid,
            next(r for r in rows if r["kind"] == "assessment" and r["evidence_id"] == evidence)[
                "hypothesis_id"
            ],
            evidence,
        )
    assert reassess(revision["hypothesis_id"])["status"] == "REQUIRES_REASSESSMENT"
    with pytest.raises(GraphError):
        compare(sid, ["unknown"])
