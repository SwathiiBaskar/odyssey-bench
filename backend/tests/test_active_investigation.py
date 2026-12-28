from app.active_investigation import discrimination, feasibility
from app import active_investigation as active
from app.active_contracts import BudgetConfig
from app.investigator.runtime import Runtime
from app.atlas import regions


def test_qualitative_discrimination_is_explicit_and_bounded():
    identical = [{"predicted_outcome": {"signature": "same"}} for _ in range(4)]
    distinct = [{"predicted_outcome": {"signature": x}} for x in ("a", "b", "c", "d")]
    assert discrimination(identical)["metric"] == "heuristic_discrimination_index"
    assert discrimination(identical)["value"] == 0
    result = discrimination(distinct)
    assert result["value"] == 1
    assert result["range"] == [0, 1]
    assert "Not Bayesian EIG" in result["explanation"]


def test_discrimination_reports_insufficient_hypotheses():
    result = discrimination([{"predicted_outcome": {"signature": "one"}}])
    assert result["value"] == 0
    assert result["status"] == "INSUFFICIENT_COMPETING_HYPOTHESES"


def test_feasibility_checks_schedule_region_and_budget():
    region = regions()[0].region_id
    world = {
        "world_id": "world-test",
        "clock": 0,
        "config": {"participants": 1, "regions": 4, "sessions": 2, "time_steps": 80},
    }
    cost = {"experiment": 4, "acquisition": 4}
    assert (
        feasibility(world, "SIMULATED_ACQUISITION", {"experiment": 8, "acquisition": 8}, cost, [region])[
            "status"
        ]
        == "FEASIBLE"
    )
    assert (
        feasibility(world, "SIMULATED_ACQUISITION", {"experiment": 2, "acquisition": 8}, cost, [region])[
            "status"
        ]
        == "BUDGET_EXCEEDED"
    )
    world["clock"] = 160
    assert (
        feasibility(world, "SIMULATED_ACQUISITION", {"experiment": 8, "acquisition": 8}, cost, [region])[
            "status"
        ]
        == "INFEASIBLE"
    )


def test_reservations_are_idempotent_and_prevent_double_spending(tmp_path, monkeypatch):
    runtime = Runtime(tmp_path)
    monkeypatch.setattr(active, "runtime", lambda: runtime)
    rid = "inv-budget-test"
    runtime.store.save({"investigation_id": rid})
    active.init_budget(rid, BudgetConfig(experiment=10, acquisition=10, processing=10, storage=10, tools=10))
    candidates = []
    for index in range(2):
        candidates.append(
            active.record(
                rid,
                "experiment_candidate",
                {
                    "experiment_candidate_id": f"candidate-{index}",
                    "feasibility_status": "FEASIBLE",
                    "required_resources": {
                        "experiment": 6,
                        "acquisition": 1,
                        "processing": 0,
                        "storage": 0,
                        "tools": 0,
                    },
                },
                key=f"candidate-{index}",
            )
        )
    first = active.reserve(rid, candidates[0]["experiment_candidate_id"], "reserve-key-0001")
    again = active.reserve(rid, candidates[0]["experiment_candidate_id"], "reserve-key-0001")
    assert first["ledger_id"] == again["ledger_id"]
    assert active.budget_state(rid)["reserved"]["experiment"] == 6
    try:
        active.reserve(rid, candidates[1]["experiment_candidate_id"], "reserve-key-0002")
    except ValueError as exc:
        assert "budget" in str(exc).lower() or "reservation" in str(exc).lower()
    else:
        raise AssertionError("An unaffordable concurrent reservation was accepted")
