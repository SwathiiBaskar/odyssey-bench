"""Execute three Increment 8 scenarios end to end through application routes."""

import argparse
import json
import time
from pathlib import Path
from fastapi.testclient import TestClient
from app.main import app


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--output", type=Path, default=Path("active-workflow-results.json"))
    output = p.parse_args().output
    with TestClient(app) as client:

        def call(path, method="GET", payload=None):
            r = client.request(method, "/api" + path, json=payload)
            if r.status_code >= 400:
                raise RuntimeError(f"{method} {path} returned {r.status_code}: {r.text}")
            return r.json()

        investigations = call("/investigations")
        sets = call("/reasoning/hypothesis-sets")
        runs = [
            r
            for r in investigations
            if r["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS")
            and any(s["investigation_id"] == r["investigation_id"] for s in sets)
        ]
        if len(runs) < 3:
            raise RuntimeError("Three completed reasoning investigations required")
        selected = runs[:3]
        set_ids = [
            next(s["set_id"] for s in sets if s["investigation_id"] == run["investigation_id"])
            for run in selected
        ]

        def world(seed):
            return call(
                "/worlds/longitudinal",
                "POST",
                {
                    "config": {
                        "seed": seed,
                        "participants": 2,
                        "sessions": 3,
                        "regions": 8,
                        "time_steps": 80,
                        "structural_density": 0.25,
                        "process_noise": 0.12,
                        "budgets": {
                            "acquisition": 100,
                            "processing": 100,
                            "storage": 100,
                            "observations": 100,
                            "experiments": 100,
                            "tools": 100,
                        },
                    },
                    "demo_schedule": False,
                    "initial_sessions": 1,
                },
            )["world_id"]

        def scenario(run_id, hset_id, wid, budget, acq=True, inter=True):
            generated = call(
                f"/investigations/{run_id}/experiments/candidates",
                "POST",
                {
                    "hypothesis_set_id": hset_id,
                    "world_id": wid,
                    "budget": budget,
                    "include_acquisition": acq,
                    "include_intervention": inter,
                },
            )
            candidates = generated["candidates"]
            assert candidates, generated
            decision = call(f"/investigations/{run_id}/experiments/rank", "POST", {})
            assert decision.get("selected_experiment_id"), decision
            candidate = call(f"/experiments/candidates/{decision['selected_experiment_id']}")
            execution = call(
                f"/investigations/{run_id}/experiments/execute?candidate_id={candidate['experiment_candidate_id']}",
                "POST",
                {
                    "idempotency_key": "verified-"
                    + candidate["experiment_candidate_id"]
                    + "-"
                    + str(time.time_ns())
                },
            )
            assert execution["status"] == "COMPLETED", execution
            outcome = call(f"/experiments/{execution['experiment_id']}/outcomes")
            assert outcome["actual"] and outcome["provenance"]["observation_ids"], outcome
            assert outcome["predicted_outcomes"] and outcome["prediction_comparisons"], outcome
            assert outcome["analyses"] and outcome["evidence_graph"]["experimental_outcome_node_ids"], outcome
            for oid in outcome["provenance"]["observation_ids"]:
                assert call(f"/simulated-observations/{oid}")["metadata"]["observation_id"] == oid
            for a in outcome["analyses"]:
                assert call(f"/analysis/runs/{a['analysis_run_id']}")["status"].startswith("COMPLETED")
            for nid in outcome["evidence_graph"]["experimental_outcome_node_ids"]:
                assert call(f"/evidence-graph/nodes/{nid}")["node_type"] == "EXPERIMENTAL_OUTCOME"
            budget_state = call(f"/investigations/{run_id}/budget")
            ledger = call(f"/investigations/{run_id}/budget/ledger")
            assert budget_state["spent"]["experiment"] > 0 and any(x["state"] == "COMMITTED" for x in ledger)
            return {
                "investigation_id": run_id,
                "world_id": wid,
                "decision": decision,
                "candidate": candidate,
                "execution": execution,
                "outcome": outcome,
                "budget": budget_state,
                "ledger": ledger,
            }

        broad = {
            "experiment": 30,
            "acquisition": 20,
            "processing": 20,
            "storage": 20,
            "tools": 20,
            "maximum_experiments": 3,
            "minimum_discrimination": 0.05,
        }
        result = {
            "A_biological_vs_acquisition": scenario(
                selected[0]["investigation_id"], set_ids[0], world(821), broad
            )
        }
        print("DONE A acquisition", flush=True)
        bid = selected[1]["investigation_id"]
        bw = world(822)
        first = scenario(bid, set_ids[1], bw, broad, False, True)
        nxt = call(f"/investigations/{bid}/active-rounds/advance", "POST", {})
        assert nxt["execution"]["status"] == "COMPLETED", nxt
        no = call(f"/experiments/{nxt['execution']['experiment_id']}/outcomes")
        assert no["comparisons"] and no["actual"], no
        nc = call(f"/experiments/candidates/{nxt['execution']['candidate_id']}")
        types = {first["candidate"]["control_configuration"]["type"], nc["control_configuration"]["type"]}
        assert types == {"sham", "non_target"}, types
        assert not (
            set(first["outcome"]["provenance"]["observation_ids"]) & set(no["provenance"]["observation_ids"])
        )
        result["B_intervention_controls"] = {
            "first": first,
            "next_round": nxt,
            "next_outcome": no,
            "rounds": call(f"/investigations/{bid}/active-rounds"),
        }
        print("DONE B controls", flush=True)
        cid = selected[2]["investigation_id"]
        tight = {
            "experiment": 6,
            "acquisition": 20,
            "processing": 20,
            "storage": 20,
            "tools": 20,
            "maximum_experiments": 3,
            "minimum_discrimination": 0.05,
        }
        c = scenario(cid, set_ids[2], world(823), tight)
        stop = call(f"/investigations/{cid}/stopping-decision")
        assert stop["status"] in (
            "REMAINING_BUDGET_INSUFFICIENT",
            "LOW_EXPECTED_INFORMATION_VALUE",
            "MAXIMUM_EXPERIMENT_COUNT_REACHED",
        ), stop
        result["C_budget_constrained"] = {"first": c, "stopping": stop}
        output.write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(
            json.dumps(
                {
                    k: {
                        "investigation_id": v.get("investigation_id")
                        or v.get("first", {}).get("investigation_id"),
                        "status": v.get("execution", v.get("first", {}).get("execution", {})).get("status"),
                        "stopping": v.get("stopping", {}).get("status"),
                    }
                    for k, v in result.items()
                },
                indent=2,
            )
        )


if __name__ == "__main__":
    main()
