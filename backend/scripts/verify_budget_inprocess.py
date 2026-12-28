"""Run a budget-limited acquisition through planning, execution, and stopping."""

import time
import uuid
from fastapi.testclient import TestClient
from app.main import app


def main():
    with TestClient(app) as c:

        def call(path, method="GET", payload=None):
            r = c.request(method, "/api" + path, json=payload)
            if r.status_code >= 400:
                raise RuntimeError(f"{method} {path}: {r.status_code} {r.text}")
            return r.json()

        rid = call("/reasoning/scenarios/C/start", "POST")["investigation_id"]
        for _ in range(1800):
            s = call(f"/investigations/{rid}/status")
            if s["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS"):
                break
            if s["status"] in ("BLOCKED", "FAILED"):
                raise RuntimeError(str(s))
            time.sleep(0.25)
        hset = call(f"/investigations/{rid}/reasoning/summary")[0]["set_id"]
        w = call(
            "/worlds/longitudinal",
            "POST",
            {
                "config": {
                    "seed": 823,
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
        budget = {
            "experiment": 6,
            "acquisition": 20,
            "processing": 20,
            "storage": 20,
            "tools": 20,
            "maximum_experiments": 3,
            "minimum_discrimination": 0.05,
        }
        call(
            f"/investigations/{rid}/experiments/candidates",
            "POST",
            {"hypothesis_set_id": hset, "world_id": w, "budget": budget},
        )
        d = call(f"/investigations/{rid}/experiments/rank", "POST", {})
        e = call(
            f"/investigations/{rid}/experiments/execute?candidate_id={d['selected_experiment_id']}",
            "POST",
            {"idempotency_key": "budget-live-" + uuid.uuid4().hex},
        )
        assert e["status"] == "COMPLETED", e
        o = call(f"/experiments/{e['experiment_id']}/outcomes")
        assert o["actual"] and o["analyses"] and o["evidence_graph"]["experimental_outcome_node_ids"]
        stop = call(f"/investigations/{rid}/stopping-decision")
        assert stop["status"] in (
            "REMAINING_BUDGET_INSUFFICIENT",
            "LOW_EXPECTED_INFORMATION_VALUE",
            "MAXIMUM_EXPERIMENT_COUNT_REACHED",
        ), stop
        print(
            {
                "investigation_id": rid,
                "experiment_id": e["experiment_id"],
                "status": e["status"],
                "observations": o["provenance"]["observation_ids"],
                "stop": stop["status"],
                "spent": stop["budget"]["spent"]["experiment"],
                "remaining": stop["budget"]["remaining"]["experiment"],
            }
        )


if __name__ == "__main__":
    main()
