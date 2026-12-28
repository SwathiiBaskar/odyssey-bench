"""Verify a real interrupted investigation resumes in a fresh API process."""

import argparse
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--data-dir", type=Path, required=True, help="Platform data containing the real fMRI observation"
    )
    args = parser.parse_args()
    backend = Path(__file__).resolve().parents[1]
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    base = f"http://127.0.0.1:{port}/api"

    def call(path, method="GET"):
        with urllib.request.urlopen(urllib.request.Request(base + path, method=method), timeout=30) as r:
            return json.load(r)

    def stop(proc):
        if proc and proc.poll() is None:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                    check=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            else:
                proc.terminate()
            proc.wait(timeout=30)

    def launch(env):
        proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
            cwd=backend,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for _ in range(300):
            if proc.poll() is not None:
                raise RuntimeError("API process exited during startup")
            try:
                call("/health")
                return proc
            except (OSError, urllib.error.URLError):
                time.sleep(0.2)
        stop(proc)
        raise RuntimeError("API startup timed out")

    with tempfile.TemporaryDirectory(prefix="neural-restart-") as temp:
        data = Path(temp) / "data"
        shutil.copytree(args.data_dir, data)
        env = {**os.environ, "NEURAL_DATA_DIR": str(data), "NEURAL_SEED_DEMO": "0"}
        proc = None
        try:
            proc = launch(env)
            rid = call("/investigator/scenarios/A/start", "POST")["investigation_id"]
            for _ in range(600):
                state = call("/investigations/" + rid + "/status")
                if state["completed_tasks"] >= 2 and state["status"] in (
                    "EXECUTING",
                    "EVALUATING_TOOL_RESULTS",
                    "REPLANNING",
                ):
                    break
                if state["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS", "FAILED", "BLOCKED"):
                    raise RuntimeError("Investigation finished before interruption")
                time.sleep(0.05)
            else:
                raise RuntimeError("No active checkpoint reached")
            checkpoints = call("/investigations/" + rid + "/checkpoints")
            assert checkpoints
            stop(proc)
            proc = launch(env)
            assert call("/investigations/" + rid + "/status")["status"] == "PAUSED"
            call("/investigations/" + rid + "/resume", "POST")
            for _ in range(1800):
                state = call("/investigations/" + rid + "/status")
                if state["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS", "FAILED", "BLOCKED"):
                    break
                time.sleep(0.2)
            assert state["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS"), state
            report = call("/investigations/" + rid + "/report")
            assert report["findings"] and report["evidence_references"]
            assert any(e["kind"] == "RECOVERY" for e in call("/investigations/" + rid + "/timeline"))
            print(
                json.dumps(
                    {
                        "investigation_id": rid,
                        "status": state["status"],
                        "checkpoints": len(checkpoints),
                        "reasoning": report.get("reasoning"),
                        "findings": len(report["findings"]),
                    }
                )
            )
        finally:
            stop(proc)


if __name__ == "__main__":
    main()
