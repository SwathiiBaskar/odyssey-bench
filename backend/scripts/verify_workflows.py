"""Execute real application investigations and verify persisted scientific records."""

import argparse
import hashlib
import json
import time
import urllib.request
import urllib.error
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--base", default="http://127.0.0.1:8000/api")
parser.add_argument("--mode", choices=["both", "prior", "reason"], default="both")
parser.add_argument("--output", type=Path, default=Path("workflow-results.json"))
args = parser.parse_args()
BASE = args.base.rstrip("/")
mode = args.mode
output = args.output
results = json.loads(output.read_text(encoding="utf-8")) if output.exists() else {}


def call(path, method="GET"):
    with urllib.request.urlopen(urllib.request.Request(BASE + path, method=method), timeout=240) as r:
        return json.load(r)


for family in ("prior", "reason") if mode == "both" else (mode,):
    for key in "ABC":
        path = ("/investigator/scenarios/" if family == "prior" else "/reasoning/scenarios/") + key + "/start"
        run = call(path, "POST")
        rid = run["investigation_id"]
        print("START", family, key, rid, flush=True)
        for _ in range(6000):
            status = call("/investigations/" + rid + "/status")
            if status["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS", "BLOCKED", "FAILED", "CANCELLED"):
                break
            time.sleep(0.3)
        else:
            raise RuntimeError("Investigation timed out")
        for attempt in range(10):
            try:
                report = call("/investigations/" + rid + "/report")
                break
            except urllib.error.HTTPError as e:
                if e.code != 404 or attempt == 9:
                    raise
                time.sleep(0.5)
        checksum = report.pop("checksum")
        assert (
            checksum
            == hashlib.sha256(
                json.dumps(report, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
            ).hexdigest()
        )
        assert report["findings"] and report["evidence_references"], status
        assert status["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS"), status
        summary = {
            "id": rid,
            "status": status["status"],
            "findings": len(report["findings"]),
            "evidence": len(report["evidence_references"]),
            "checksum": True,
            "sources": report["data_sources"],
            "warnings": report["limitations"],
        }
        if family == "reason":
            sets = call("/investigations/" + rid + "/reasoning/summary")
            assert sets and report["reasoning"]["set_id"] == sets[0]["set_id"], report.get("reasoning")
            records = sets[0]["records"]
            counts = {
                k: sum(r["kind"] == k for r in records)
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
            assert counts["hypothesis"] and counts["assessment"] and counts["abstention"], counts
            summary.update(
                set_id=sets[0]["set_id"],
                counts=counts,
                comparisons=[r["outcome"] for r in records if r["kind"] == "comparison"],
                revisions=[r for r in records if r["kind"] == "revision"],
                assessments=[r["relationship"] for r in records if r["kind"] == "assessment"],
            )
        results[family + "_" + key] = summary
        output.write_text(json.dumps(results, indent=2), encoding="utf-8")
        print("DONE", family, key, summary.get("counts"), status["status"], flush=True)
