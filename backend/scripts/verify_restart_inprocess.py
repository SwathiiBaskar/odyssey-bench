"""Exercise persisted checkpoint recovery through a fresh API runtime instance."""

import json
import time
from fastapi.testclient import TestClient
from app.main import app
from app.investigator.routes import runtime, runtime_for


def request(client, path, method="GET"):
    response = client.request(method, "/api" + path)
    if response.status_code >= 400:
        raise RuntimeError(f"{method} {path}: {response.status_code} {response.text}")
    return response.json()


def main():
    with TestClient(app) as client:
        rid = request(client, "/reasoning/scenarios/A/start", "POST")["investigation_id"]
        for _ in range(6000):
            state = request(client, f"/investigations/{rid}/status")
            if state["completed_tasks"] >= 2 and state["status"] in (
                "EXECUTING",
                "EVALUATING_TOOL_RESULTS",
                "REPLANNING",
            ):
                break
            if state["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS", "FAILED", "BLOCKED"):
                raise RuntimeError("Investigation completed before checkpoint pause")
            time.sleep(0.05)
        else:
            raise RuntimeError("No active checkpoint reached")
        checkpoints = request(client, f"/investigations/{rid}/checkpoints")
        if not checkpoints:
            raise AssertionError("No persisted checkpoint")
        request(client, f"/investigations/{rid}/pause", "POST")
        paused = runtime().store.get(rid)
        paused["status"] = "EXECUTING"
        paused["stop_reason"] = "Simulated process interruption after durable checkpoint"
        runtime().store.save(paused)
    runtime_for.cache_clear()
    with TestClient(app) as recovered_client:
        recovered = request(recovered_client, f"/investigations/{rid}/status")
        assert recovered["status"] == "PAUSED", recovered
        request(recovered_client, f"/investigations/{rid}/resume", "POST")
        for _ in range(1800):
            final = request(recovered_client, f"/investigations/{rid}/status")
            if final["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS", "FAILED", "BLOCKED"):
                break
            time.sleep(0.2)
        assert final["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS"), final
        report = request(recovered_client, f"/investigations/{rid}/report")
        assert report["findings"] and report["evidence_references"], report
        timeline = request(recovered_client, f"/investigations/{rid}/timeline")
        assert any(e["kind"] == "RECOVERY" for e in timeline), timeline
        result = {
            "investigation_id": rid,
            "status": final["status"],
            "checkpoints": len(checkpoints),
            "findings": len(report["findings"]),
            "recovery_event": True,
            "report_id": report["report_id"],
        }
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
