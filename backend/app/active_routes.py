"""Persistent APIs for candidate generation, budgets, execution, and review."""

from fastapi import APIRouter, HTTPException
from . import active_investigation as active
from .active_contracts import CandidateRequest, ReserveRequest, ExecuteRequest, AdvanceRequest, BudgetConfig

router = APIRouter(prefix="/api", tags=["Active investigation"])


def guard(fn):
    try:
        return fn()
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/investigations/{rid}/experiments/candidates")
def create_candidates(rid: str, req: CandidateRequest):
    return guard(lambda: active.generate(rid, req))


@router.get("/investigations/{rid}/experiments/candidates")
def candidates(rid: str):
    return active.records(rid, "experiment_candidate")


@router.get("/experiments/candidates/{candidate_id}")
def candidate(candidate_id: str):
    item = next(
        (
            x
            for run in active.runtime().store.list()
            for x in active.records(run["investigation_id"], "experiment_candidate")
            if x["experiment_candidate_id"] == candidate_id
        ),
        None,
    )
    if not item:
        raise HTTPException(404, "Candidate not found")
    return item


@router.post("/investigations/{rid}/experiments/rank")
def rank(rid: str):
    return guard(lambda: active.rank(rid))


@router.post("/investigations/{rid}/experiments/select")
def select(rid: str):
    return guard(lambda: active.rank(rid))


@router.get("/investigations/{rid}/experiments/decisions")
def decisions(rid: str):
    return active.records(rid, "experiment_decision")


@router.get("/investigations/{rid}/budget")
def budget(rid: str):
    value = active.budget_state(rid)
    if not value:
        raise HTTPException(404, "No active investigation budget")
    return value


@router.get("/investigations/{rid}/budget/ledger")
def ledger(rid: str):
    return active.records(rid, "budget_ledger")


@router.post("/investigations/{rid}/budget/reserve")
def reserve(rid: str, req: ReserveRequest, candidate_id: str):
    return guard(lambda: active.reserve(rid, candidate_id, req.idempotency_key))


@router.post("/investigations/{rid}/experiments/execute")
def execute(rid: str, req: ExecuteRequest, candidate_id: str):
    return guard(lambda: active.execute(rid, candidate_id, req.idempotency_key))


def experiment_record(experiment_id):
    for run in active.runtime().store.list():
        for item in active.records(run["investigation_id"], "experiment_execution"):
            if item.get("experiment_id") == experiment_id or item.get("record_id") == experiment_id:
                return run["investigation_id"], item
    raise HTTPException(404, "Experiment not found")


@router.get("/experiments/{experiment_id}")
def experiment(experiment_id: str):
    rid, item = experiment_record(experiment_id)
    return {**item, "outcome": active.get_record(rid, item["outcome_id"]) if item.get("outcome_id") else None}


@router.get("/experiments/{experiment_id}/status")
def experiment_status(experiment_id: str):
    return experiment_record(experiment_id)[1]


@router.get("/experiments/{experiment_id}/predictions")
def predictions(experiment_id: str):
    rid, item = experiment_record(experiment_id)
    candidate = active.get_record(rid, item["candidate_id"])
    return candidate["predicted_outcomes"]


@router.get("/experiments/{experiment_id}/outcomes")
def outcomes(experiment_id: str):
    rid, item = experiment_record(experiment_id)
    return (
        active.get_record(rid, item["outcome_id"]) if item.get("outcome_id") else {"status": item["status"]}
    )


@router.get("/experiments/{experiment_id}/controls")
def controls(experiment_id: str):
    rid, item = experiment_record(experiment_id)
    outcome = active.get_record(rid, item["outcome_id"]) if item.get("outcome_id") else {}
    return outcome.get("comparisons", [])


@router.get("/experiments/{experiment_id}/comparison")
def comparison(experiment_id: str):
    rid, item = experiment_record(experiment_id)
    return (
        active.get_record(rid, item["outcome_id"]) if item.get("outcome_id") else {"status": item["status"]}
    )


@router.get("/investigations/{rid}/active-rounds")
def rounds(rid: str):
    return active.records(rid, "active_round")


@router.post("/investigations/{rid}/active-rounds/advance")
def advance_round(rid: str, req: AdvanceRequest):
    rounds_now = active.records(rid, "active_round")
    outcomes = active.records(rid, "actual_outcome")
    budget_now = active.budget_state(rid)
    latest = outcomes[-1] if outcomes else None
    updated_set = (latest or {}).get("evidence_graph", {}).get("reasoning_set_id")
    previous_control = None
    if (
        updated_set
        and budget_now
        and updated_set != active.records(rid, "experiment_candidate")[-1]["hypothesis_set_id"]
    ):
        previous_candidate = active.get_record(rid, latest["candidate_id"])
        previous_control = previous_candidate.get("control_configuration", {}).get("type")
        generated = active.generate(
            rid,
            CandidateRequest(
                hypothesis_set_id=updated_set,
                world_id=(latest.get("provenance") or {}).get("world_id")
                or active.records(rid, "experiment_candidate")[-1]["world_id"],
                budget=BudgetConfig.model_validate(budget_now["allocation"]),
                include_acquisition=False,
                include_intervention=True,
            ),
        )
        if previous_control:
            for candidate in generated["candidates"]:
                if candidate.get("control_configuration", {}).get("type") == previous_control:
                    active.runtime().store.update_record(
                        candidate["record_id"],
                        {
                            "feasibility_status": "INFEASIBLE",
                            "selection_status": "CONTROL_ALREADY_USED",
                            "feasibility": {
                                "status": "INFEASIBLE",
                                "reasons": ["The active round requires a different matched control"],
                            },
                        },
                    )
    decision = active.rank(rid)
    if not decision.get("selected_experiment_id"):
        return {"decision": decision, "stopping": active.stopping(rid)}
    next_round = len(rounds_now) + 1
    if req.expected_round is not None and req.expected_round != next_round:
        raise HTTPException(409, "Active round changed")
    result = active.execute(rid, decision["selected_experiment_id"], f"active-round-{next_round:04d}")
    replanned = active.rank(rid)
    return {"execution": result, "next_decision": replanned, "stopping": active.stopping(rid)}


@router.get("/investigations/{rid}/stopping-decision")
def stopping(rid: str):
    return active.stopping(rid)


@router.get("/investigations/{rid}/experiment-history")
def history(rid: str):
    return {
        kind: active.records(rid, kind)
        for kind in (
            "experiment_candidate",
            "experiment_decision",
            "budget_ledger",
            "experiment_execution",
            "actual_outcome",
            "active_round",
        )
    }
