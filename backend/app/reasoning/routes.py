"""Persistent reasoning API. Mutations are restricted to scoped investigator records."""

from fastapi import APIRouter, HTTPException
from . import service
from .contracts import (
    CompareRequest,
    EvaluateRequest,
    RevisionRequest,
    ReasoningPolicy,
    SetRequest,
    BayesianRequest,
)
from ..evidence_repository import GraphError, Conflict
from ..investigator.store import InvestigationStore
from ..investigator.routes import runtime
from . import scenarios

router = APIRouter(prefix="/api", tags=["Scientific reasoning"])


@router.get("/reasoning/scenarios")
def scenario_list():
    rt = runtime()
    return scenarios.candidates(rt.gateway, rt.store)


@router.post("/reasoning/scenarios/{key}/start")
def start_scenario(key: str):
    rt = runtime()
    if key in ("A", "C"):
        scenarios.prepare(rt.gateway, rt.store.root)
    scenario = scenarios.candidates(rt.gateway, rt.store).get(key)
    if not scenario or not scenario.get("objective"):
        raise HTTPException(409, "Required observations are unavailable")
    run = rt.create(scenario["objective"])
    return rt.launch(run["investigation_id"])


def guard(fn, *args):
    try:
        return fn(*args)
    except Conflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except GraphError as exc:
        raise HTTPException(422, str(exc)) from exc


def run_for(rid):
    run = InvestigationStore().get(rid)
    if not run:
        raise HTTPException(404, "Investigation not found")
    return run


def records_for_hypothesis(hid, kind=None):
    return [
        r
        for s in service.get_sets()
        for r in s["records"]
        if r.get("hypothesis_id") == hid or (r["kind"] == "hypothesis" and r["id"] == hid)
        if kind is None or r["kind"] == kind
    ]


@router.post("/investigations/{rid}/reasoning/generate-hypotheses")
def generate(rid: str, policy: ReasoningPolicy | None = None):
    run = run_for(rid)
    if not run.get("findings") and run["status"] not in ("BLOCKED", "COMPLETED", "COMPLETED_WITH_WARNINGS"):
        raise HTTPException(409, "Investigation has not completed findings synthesis")
    return guard(service.generate, run, None, policy)


@router.get("/reasoning/hypothesis-sets")
def sets():
    return service.get_sets()


@router.get("/reasoning/hypothesis-sets/{sid}")
def get_set(sid: str):
    return guard(service.get_set, sid)


@router.get("/reasoning/hypothesis-sets/{sid}/comparison")
def comparison(sid: str):
    return [r for r in guard(service.get_set, sid)["records"] if r["kind"] == "comparison"]


@router.get("/investigations/{rid}/reasoning/summary")
def summary(rid: str):
    run_for(rid)
    return service.get_sets(investigation=rid)


@router.get("/investigations/{rid}/reasoning/hypotheses")
def hypotheses(rid: str):
    return [r for s in summary(rid) for r in s["records"] if r["kind"] == "hypothesis"]


@router.get("/investigations/{rid}/reasoning/history")
def history(rid: str):
    return [r for s in summary(rid) for r in s["records"]]


@router.get("/investigations/{rid}/reasoning/abstentions")
def abstentions(rid: str):
    return [r for r in history(rid) if r["kind"] == "abstention"]


@router.post("/reasoning/assessments")
def assessment(req: EvaluateRequest):
    return guard(service.evaluate, req.set_id, req.hypothesis_id, req.evidence_id)


@router.get("/reasoning/assessments")
def assessments():
    return [r for s in service.get_sets() for r in s["records"] if r["kind"] == "assessment"]


@router.get("/reasoning/assessments/{aid}")
def get_assessment(aid: str):
    item = next((r for r in assessments() if r["record_id"] == aid), None)
    if not item:
        raise HTTPException(404, "Assessment not found")
    return item


@router.get("/reasoning/hypotheses/{hid}/evidence-assessments")
def hypothesis_assessments(hid: str):
    return records_for_hypothesis(hid, "assessment")


@router.get("/reasoning/hypotheses/{hid}/predictions")
def predictions(hid: str):
    return records_for_hypothesis(hid, "prediction")


@router.post("/reasoning/predictions/evaluate")
def evaluate_prediction(req: EvaluateRequest):
    guard(service.evaluate, req.set_id, req.hypothesis_id, req.evidence_id)
    return [r for r in predictions(req.hypothesis_id) if req.evidence_id in r["evidence_ids"]]


@router.post("/reasoning/compare")
def compare(req: CompareRequest):
    return guard(service.compare, req.set_id, req.hypothesis_ids)


@router.post("/reasoning/bayesian-estimates")
def bayesian(req: BayesianRequest):
    return guard(service.bayesian_estimate, req)


@router.get("/reasoning/comparisons/{cid}")
def get_comparison(cid: str):
    item = next(
        (
            r
            for s in service.get_sets()
            for r in s["records"]
            if r["kind"] == "comparison" and r["record_id"] == cid
        ),
        None,
    )
    if not item:
        raise HTTPException(404, "Comparison not found")
    return item


@router.get("/reasoning/hypotheses/{hid}/uncertainty")
def uncertainty(hid: str):
    return records_for_hypothesis(hid, "uncertainty")


@router.get("/reasoning/hypotheses/{hid}/causal")
def causal(hid: str):
    return records_for_hypothesis(hid, "causal")


@router.post("/reasoning/causal-assessments")
def assess_causal(req: EvaluateRequest):
    guard(service.evaluate, req.set_id, req.hypothesis_id, req.evidence_id)
    return guard(service.causal_assessment, req.set_id, req.hypothesis_id)


@router.get("/reasoning/causal-assessments/{aid}")
def get_causal(aid: str):
    item = next(
        (
            r
            for s in service.get_sets()
            for r in s["records"]
            if r["kind"] == "causal" and r["record_id"] == aid
        ),
        None,
    )
    if not item:
        raise HTTPException(404, "Causal assessment not found")
    return item


@router.post("/reasoning/abstentions")
def abstention(req: SetRequest):
    return guard(service.abstain, req.set_id)


@router.get("/reasoning/hypotheses/{hid}/history")
def hypothesis_history(hid: str):
    return records_for_hypothesis(hid)


@router.post("/reasoning/hypotheses/{hid}/reassess")
def reassess(hid: str):
    return guard(service.reassess, hid)


@router.post("/reasoning/hypotheses/{hid}/revise")
def revise(hid: str, req: RevisionRequest):
    return guard(service.propose_revision, hid, req)
