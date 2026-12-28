"""Run all six legacy reference workflows and record successes and abstentions."""

import argparse
import hashlib
import json
import time
from pathlib import Path
from fastapi.testclient import TestClient
from app.main import app
from app.investigator.routes import runtime


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--output", type=Path, default=Path("increment8-prior-live.json"))
    out = p.parse_args().output
    results = {}
    with TestClient(app) as client:

        def call(path, method="GET"):
            r = client.request(method, "/api" + path)
            if r.status_code >= 400:
                raise RuntimeError(f"{method} {path} returned {r.status_code}: {r.text}")
            return r.json()

        for family in ("prior", "reason"):
            for key in "ABC":
                try:
                    route = "/investigator/scenarios/" if family == "prior" else "/reasoning/scenarios/"
                    rid = call(route + key + "/start", "POST")["investigation_id"]
                    print("START", family, key, rid, flush=True)
                    final = None
                    for _ in range(7200):
                        status = call("/investigations/" + rid + "/status")
                        if status["status"] in (
                            "COMPLETED",
                            "COMPLETED_WITH_WARNINGS",
                            "BLOCKED",
                            "FAILED",
                            "CANCELLED",
                        ):
                            final = status
                            break
                        if status["status"] == "PAUSED":
                            worker = runtime().workers.get(rid)
                            if worker and worker.is_alive():
                                worker.join(timeout=30)
                            try:
                                call("/investigations/" + rid + "/resume", "POST")
                            except RuntimeError as exc:
                                if "409" in str(exc):
                                    final = {**status, "resume_error": str(exc)}
                                    break
                                raise
                        time.sleep(0.3)
                    if final is None:
                        final = status
                    item = {
                        "id": rid,
                        "status": final["status"],
                        "budgets": final.get("budgets"),
                        "stop_reason": final.get("stop_reason"),
                    }
                    try:
                        report = call("/investigations/" + rid + "/report")
                        checksum = report.pop("checksum")
                        item.update(
                            report_available=True,
                            checksum_valid=checksum
                            == hashlib.sha256(
                                json.dumps(
                                    report, sort_keys=True, separators=(",", ":"), allow_nan=False
                                ).encode()
                            ).hexdigest(),
                            findings=len(report.get("findings", [])),
                            evidence=len(report.get("evidence_references", [])),
                            limitations=report.get("limitations", []),
                            sources=report.get("data_sources", []),
                        )
                        if family == "reason" and report.get("reasoning"):
                            sets = call("/investigations/" + rid + "/reasoning/summary")
                            item["reasoning_set_count"] = len(sets)
                            item["reasoning_records"] = (
                                {
                                    k: sum(x["kind"] == k for x in sets[0]["records"])
                                    for k in (
                                        "hypothesis",
                                        "prediction",
                                        "assessment",
                                        "dependence",
                                        "comparison",
                                        "abstention",
                                        "revision",
                                    )
                                }
                                if sets
                                else {}
                            )
                    except Exception as exc:
                        item.update(report_available=False, report_error=str(exc))
                    results[family + "_" + key] = item
                except Exception as exc:
                    results[family + "_" + key] = {"status": "HARNESS_ERROR", "error": str(exc)}
                out.write_text(json.dumps(results, indent=2), encoding="utf-8")
                print("DONE", family, key, results[family + "_" + key], flush=True)
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
