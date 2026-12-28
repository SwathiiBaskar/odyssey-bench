"""Persistent execution runtime. Scientific decisions are supplied by the policy."""

import hashlib
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from . import policy
from .interfaces import InvestigatorPolicy
from .contracts import Objective, ToolResult, VERSION
from .store import InvestigationStore, uid
from .tools import Gateway
from ..analysis_service import checksum
from ..observations import now

TERMINAL = {"COMPLETED", "COMPLETED_WITH_WARNINGS", "BLOCKED", "FAILED", "CANCELLED"}
ACTIVE = {
    "INITIALIZING",
    "DISCOVERING",
    "PLANNING",
    "EXECUTING",
    "EVALUATING_TOOL_RESULTS",
    "REPLANNING",
    "SYNTHESISING",
    "REPORTING",
}
TRANSITIONS = {
    "CREATED": {"INITIALIZING", "CANCELLED"},
    "INITIALIZING": {"DISCOVERING", "EXECUTING", "PAUSED", "FAILED"},
    "DISCOVERING": {"PLANNING", "PAUSED", "FAILED"},
    "PLANNING": {"EXECUTING", "PAUSED", "FAILED"},
    "EXECUTING": {"EVALUATING_TOOL_RESULTS", "SYNTHESISING", "PAUSED", "FAILED", "CANCELLED"},
    "EVALUATING_TOOL_RESULTS": {"EXECUTING", "REPLANNING", "PAUSED", "FAILED", "CANCELLED"},
    "REPLANNING": {"EXECUTING", "PAUSED", "FAILED", "CANCELLED"},
    "SYNTHESISING": {"EXECUTING", "REPORTING", "PAUSED", "FAILED", "CANCELLED"},
    "REPORTING": TERMINAL | {"PAUSED"},
    "PAUSED": {"INITIALIZING", "CANCELLED"},
}
EXECUTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix="scientific-tool")


class Runtime:
    def __init__(self, root=None, gateway=None, policy_impl: InvestigatorPolicy | None = None):
        self.policy = policy_impl or policy
        self.store = InvestigationStore(root)
        self.gateway = gateway or Gateway(self.store.root)
        self.workers = {}
        self.lock = threading.RLock()

    def create(self, objective):
        obj = Objective.model_validate(objective).model_dump()
        rid = uid("inv")
        run = {
            "investigation_id": rid,
            "objective": obj,
            "objective_id": uid("obj"),
            "created_at": now(),
            "status": "CREATED",
            "policy_version": self.policy.POLICY,
            "agent_version": VERSION,
            "tasks": [],
            "plan_versions": [],
            "catalog": {
                "datasets": [],
                "cohorts": [],
                "participants": [],
                "sessions": [],
                "observations": [],
            },
            "quality": {},
            "analysis_results": {},
            "uncertainties": {},
            "lineage": {},
            "evidence": {},
            "provenance": {},
            "findings": [],
            "warnings": [],
            "budgets": {"tool_calls": 0, "analyses": 0, "steps": 0, "elapsed_seconds": 0},
            "current_task": None,
            "stop_reason": None,
            "report_id": None,
        }
        self.store.save(run)
        self.event(run, "CREATED", "Research objective created")
        return run

    def event(self, run, kind, message, **extra):
        return self.store.record(
            run["investigation_id"],
            "event",
            {"kind": kind, "message": message, "state": run["status"], **extra},
        )

    def transition(self, run, state):
        old = run["status"]
        if old == state:
            return
        if state not in TRANSITIONS.get(old, set()):
            raise ValueError("Invalid transition " + old + " -> " + state)
        run["status"] = state
        self.store.save(run)
        self.event(run, "STATE", old + " → " + state)

    def plan(self, run, reason):
        number = len(run["plan_versions"]) + 1
        snapshot = self.store.record(
            run["investigation_id"], "plan", {"version": number, "reason": reason, "tasks": run["tasks"]}
        )
        run["plan_versions"].append(snapshot["record_id"])
        self.event(run, "PLAN", reason, plan_version=number)
        self.store.save(run)

    def recover(self):
        for run in self.store.list():
            if run["status"] in ACTIVE:
                old = run["status"]
                run["status"] = "PAUSED"
                run["stop_reason"] = "Server restarted during " + old
                for task in run["tasks"]:
                    if task["status"] == "RUNNING":
                        task["status"] = "PENDING"
                self.store.save(run)
                self.store.checkpoint(run)
                self.event(run, "RECOVERY", "Interrupted run paused for explicit resume")

    def launch(self, rid, resume=False):
        with self.lock:
            run = self.store.get(rid)
            if not run:
                raise KeyError(rid)
            expected = "PAUSED" if resume else "CREATED"
            if run["status"] != expected or (rid in self.workers and self.workers[rid].is_alive()):
                raise ValueError("Investigation cannot start from " + run["status"])
            if resume:
                self.revalidate(run)
                run["stop_reason"] = None
                self.store.record(rid, "control", {"command": "resume"})
            self.transition(run, "INITIALIZING")
            worker = threading.Thread(
                target=self.execute, args=(run,), daemon=True, name="investigation-" + rid
            )
            self.workers[rid] = worker
            worker.start()
            return run

    def control(self, rid, command):
        with self.lock:
            run = self.store.get(rid)
            if not run:
                raise KeyError(rid)
            if command == "cancel" and run["status"] in ("CREATED", "PAUSED"):
                run["stop_reason"] = "User cancelled"
                self.transition(run, "CANCELLED")
                self.store.checkpoint(run)
            elif run["status"] in ACTIVE:
                self.store.record(rid, "control", {"command": command})
            else:
                raise ValueError("Cannot " + command + " from " + run["status"])
            return self.store.get(rid)

    def requested(self, rid):
        controls = self.store.records(rid, "control")
        return controls[-1]["command"] if controls else None

    def revalidate(self, run):
        if run["policy_version"] != self.policy.POLICY:
            raise ValueError("Policy version changed; create a new investigation")
        checkpoints = self.store.records(run["investigation_id"], "checkpoint")
        if checkpoints and checksum(checkpoints[-1]["snapshot"]) != checkpoints[-1]["checksum"]:
            raise ValueError("Checkpoint checksum mismatch")
        for oid, meta in run["quality"].items():
            result = self.gateway.invoke("get_observation_metadata", {"id": oid})
            if (
                result.status != "SUCCESS"
                or result.data.get("checksum") != meta.get("checksum")
                or (result.data.get("version_status") in ("STALE", "INVALIDATED", "SUPERSEDED", "WITHDRAWN"))
            ):
                raise ValueError("Observation version changed: " + oid)
        for result in run["analysis_results"].values():
            checked = self.gateway.invoke("get_analysis_result", {"id": result["analysis_run_id"]})
            if checked.status != "SUCCESS" or checked.data.get("method_version") != result.get(
                "method_version"
            ):
                raise ValueError("Analysis artifact or method version changed")
        for oid, line in list(run["lineage"].items()):
            result = self.gateway.invoke("inspect_observation_lineage", {"id": oid})
            if (
                result.status != "SUCCESS"
                or result.data.get("checksum") != line.get("checksum")
                or (result.data.get("artifact_checksums") != line.get("artifact_checksums"))
            ):
                raise ValueError("Observation changed; start a new investigation: " + oid)
        for rid, evidence in run["evidence"].items():
            result = self.gateway.invoke("inspect_evidence", {"id": evidence["evidence_id"]})
            if result.status != "SUCCESS" or result.data.get("status") in {
                "STALE",
                "INVALIDATED",
                "SUPERSEDED",
                "WITHDRAWN",
            }:
                raise ValueError("Evidence is no longer current: " + rid)
        for task in run["tasks"]:
            if task["status"] == "RUNNING":
                task["status"] = "PENDING"
        self.event(run, "REVALIDATED", "Input lineage and registered evidence checked on resume")

    def execute(self, run):
        rid = run["investigation_id"]
        start = time.monotonic()
        base = run["budgets"]["elapsed_seconds"]

        def tick():
            run["budgets"]["elapsed_seconds"] = round(base + time.monotonic() - start, 3)

        try:
            if not run["tasks"]:
                self.transition(run, "DISCOVERING")
                self.transition(run, "PLANNING")
                self.policy.initialize(run)
                self.plan(run, "Initial discovery plan")
            self.transition(run, "EXECUTING")
            while True:
                tick()
                command = self.requested(rid)
                if command in ("pause", "cancel"):
                    run["stop_reason"] = "User requested " + command
                    self.transition(run, "PAUSED" if command == "pause" else "CANCELLED")
                    self.store.checkpoint(run)
                    return
                task = self.policy.ready(run)
                if not task:
                    old = len(run["tasks"])
                    if self.policy.schedule_next(run):
                        self.plan(
                            run,
                            "Plan expanded from discovered results"
                            if not run.get("finalizing")
                            else "Scientific coverage assessed; finalize",
                        )
                        continue
                    if len(run["tasks"]) == old:
                        raise RuntimeError("No executable task in unfinished plan")
                task = self.policy.ready(run)
                if not task:
                    raise RuntimeError("Plan has no executable task")
                obj = run["objective"]
                local = task["task_type"] in ("SYNTHESISE_FINDINGS", "GENERATE_REPORT")
                limit = None
                if not local and run["budgets"]["steps"] >= obj["maximum_steps"]:
                    limit = "Maximum steps reached"
                if not local and run["budgets"]["elapsed_seconds"] >= obj["maximum_runtime"]:
                    limit = "Maximum runtime reached"
                if limit:
                    run["stop_reason"] = limit
                    self.policy.warn(run, limit)
                    for t in run["tasks"]:
                        if t["status"] == "PENDING" and t["task_type"] not in (
                            "SYNTHESISE_FINDINGS",
                            "GENERATE_REPORT",
                        ):
                            t.update(status="SKIPPED", failure_information=limit)
                    run["finalizing"] = False
                    self.event(run, "REPLAN", limit)
                    self.plan(run, limit)
                    continue
                if task["required_tools"] and run["budgets"]["tool_calls"] >= obj["tool_budget"]:
                    run["stop_reason"] = "Tool budget exhausted"
                    self.policy.warn(run, run["stop_reason"])
                    for t in run["tasks"]:
                        if t["status"] == "PENDING" and t["required_tools"]:
                            t.update(status="SKIPPED", failure_information=run["stop_reason"])
                    self.event(run, "REPLAN", run["stop_reason"])
                    self.plan(run, run["stop_reason"])
                    continue
                run["current_task"] = task["task_id"]
                task["status"] = "RUNNING"
                task["attempts"] += 1
                if not local:
                    run["budgets"]["steps"] += 1
                self.store.save(run)
                tool = task["required_tools"][0] if task["required_tools"] else None
                decision = self.store.record(
                    rid,
                    "decision",
                    {
                        "task_id": task["task_id"],
                        "tool_id": tool,
                        "policy": self.policy.POLICY,
                        "observed_facts": {
                            "completed_tasks": sum(t["status"] == "COMPLETED" for t in run["tasks"]),
                            "analyses_used": run["budgets"]["analyses"],
                            "warning_count": len(run["warnings"]),
                        },
                        "alternatives": [t["task_id"] for t in run["tasks"] if t["status"] == "PENDING"],
                        "selected_action": task["task_type"],
                        "reason": task["decision_rationale"],
                        "expected_output": tool or task["task_type"],
                        "actual_result": "PENDING",
                    },
                )
                if tool:
                    result, call_id = self.call(run, task, tool)
                    self.transition(run, "EVALUATING_TOOL_RESULTS")
                    task["result_references"] = [call_id] if call_id else []
                    task["status"] = (
                        "COMPLETED"
                        if result.status in ("SUCCESS", "SUCCESS_WITH_WARNINGS", "PARTIAL")
                        else "FAILED"
                    )
                    if task["status"] == "FAILED":
                        task["failure_information"] = result.error or result.status
                    before = len(run["tasks"])
                    self.policy.on_result(run, task, result.model_dump())
                    target = task["target"]
                    oid = target.get("observation_id")
                    meta = run["quality"].get(oid, {})
                    if oid:
                        scope = meta.get("participant_id") or oid
                        self.store.record(
                            rid,
                            "memory",
                            {
                                "scope_type": "session" if meta.get("session_id") else "observation",
                                "participant_id": meta.get("participant_id"),
                                "session_id": meta.get("session_id"),
                                "observation_id": oid,
                                "analysis_run_id": target.get("analysis_run_id"),
                                "source_checksum": meta.get("checksum"),
                                "tool_call_id": call_id,
                                "source": tool,
                                "result_status": result.status,
                                "status": "CURRENT" if task["status"] == "COMPLETED" else "FAILED",
                            },
                            scope=scope,
                        )
                    self.store.update_record(
                        decision["record_id"], {"actual_result": result.status, "tool_call_id": call_id}
                    )
                    if task["task_type"] == "REASONING" and result.status == "SUCCESS":
                        self.event(run, "REASONING", "Scientific reasoning persisted", set_id=result.data["set_id"])
                        self.store.record(rid, "memory", {"scope_type":"investigation",
                            "source":"scientific_reasoning", "reference":result.data["set_id"],
                            "status":"CURRENT"}, scope=rid)
                    self.store.save(run)
                    if len(run["tasks"]) != before:
                        self.plan(run, "Expanded plan after " + task["task_type"])
                    if task["status"] == "FAILED" or result.status in ("PARTIAL", "SUCCESS_WITH_WARNINGS"):
                        self.transition(run, "REPLANNING")
                        self.event(
                            run,
                            "REPLAN",
                            "Result requires review: " + task["task_type"],
                            result_status=result.status,
                        )
                        self.plan(run, "Review " + task["task_type"] + " after " + result.status)
                    self.transition(run, "EXECUTING")
                elif task["task_type"] == "SYNTHESISE_FINDINGS":
                    self.transition(run, "SYNTHESISING")
                    self.synthesise(run)
                    task["status"] = "COMPLETED"
                    self.store.update_record(decision["record_id"], {"actual_result": "SUCCESS"})
                    self.store.save(run)
                    self.transition(run, "EXECUTING")
                else:
                    if run["status"] == "EXECUTING":
                        self.transition(run, "SYNTHESISING")
                        self.transition(run, "REPORTING")
                    self.report(run)
                    task["status"] = "COMPLETED"
                    run["current_task"] = None
                    self.store.update_record(decision["record_id"], {"actual_result": "SUCCESS"})
                    self.store.save(run)
                    final = (
                        "BLOCKED"
                        if not run["findings"]
                        else "COMPLETED_WITH_WARNINGS"
                        if run["warnings"] or run["stop_reason"]
                        else "COMPLETED"
                    )
                    self.transition(run, final)
                    self.store.checkpoint(run)
                    return
                tick()
                self.store.save(run)
                self.store.checkpoint(run)
        except Exception as exc:
            run["stop_reason"] = "Runtime failure: " + type(exc).__name__
            self.event(run, "ERROR", run["stop_reason"])
            if run["status"] not in TERMINAL:
                if "FAILED" in TRANSITIONS.get(run["status"], set()):
                    self.transition(run, "FAILED")
                else:
                    run["status"] = "FAILED"
                    self.store.save(run)
            self.store.checkpoint(run)

    def call(self, run, task, tool):
        rid = run["investigation_id"]
        key = "call-" + hashlib.sha256((rid + task["task_id"] + tool).encode()).hexdigest()[:32]
        previous = self.store.record_get(key)
        if previous and previous.get("result"):
            return ToolResult.model_validate(previous["result"]), key
        spec = self.gateway.registry.get(tool)
        if not spec or (previous and not spec.idempotent):
            return ToolResult(status="NON_RETRYABLE_FAILURE", error="Unsafe or unknown tool replay"), None
        obj = run["objective"]
        analysis = tool.startswith("request_")
        if analysis and run["budgets"]["analyses"] >= obj["analysis_budget"]:
            return ToolResult(status="RESOURCE_LIMIT", error="Analysis budget exhausted"), None
        run["budgets"]["tool_calls"] += 1
        if analysis:
            run["budgets"]["analyses"] += 1
        self.store.save(run)
        if not previous:
            previous = self.store.record(
                rid,
                "tool_call",
                {
                    "task_id": task["task_id"],
                    "tool_id": tool,
                    "input": task["tool_input"],
                    "reason": task["decision_rationale"],
                    "status": "RUNNING",
                    "started_at": now(),
                    "attempts": 1,
                    "retry_history": [],
                },
                key=key,
            )
        else:
            self.store.update_record(
                key,
                {
                    "attempts": previous["attempts"] + 1,
                    "retry_history": previous["retry_history"] + ["Interrupted replay"],
                },
            )
        self.event(run, "TOOL_START", tool, tool_call_id=key)
        started = time.monotonic()
        for attempt in range(2):
            timeout = min(
                spec.timeout,
                max(
                    0.01,
                    obj["maximum_runtime"] - run["budgets"]["elapsed_seconds"] - (time.monotonic() - started),
                ),
            )
            future = EXECUTOR.submit(
                self.gateway.invoke,
                tool,
                task["tool_input"],
                {
                    "investigation_id": rid,
                    "timeout": timeout,
                    "participant_ids": run["objective"]["target_participant_ids"],
                },
            )
            try:
                result = future.result(timeout=timeout)
            except FutureTimeout:
                result = ToolResult(status="TIMEOUT", error="Tool execution exceeded its time limit")
            except Exception as exc:
                result = ToolResult(status="RETRYABLE_FAILURE", error=type(exc).__name__)
            if (
                result.status != "RETRYABLE_FAILURE"
                or attempt
                or not spec.idempotent
                or run["budgets"]["tool_calls"] >= obj["tool_budget"]
                or (analysis and run["budgets"]["analyses"] >= obj["analysis_budget"])
                or timeout < 1
            ):
                break
            run["budgets"]["tool_calls"] += 1
            if analysis:
                run["budgets"]["analyses"] += 1
            self.store.save(run)
            current = self.store.record_get(key)
            self.store.update_record(
                key,
                {
                    "attempts": current["attempts"] + 1,
                    "retry_history": current["retry_history"] + [result.error or result.status],
                },
            )
        self.store.update_record(
            key,
            {
                "status": result.status,
                "result": result.model_dump(),
                "completed_at": now(),
                "duration_seconds": round(time.monotonic() - started, 3),
            },
        )
        self.event(run, "TOOL_RESULT", tool + " · " + result.status, tool_call_id=key)
        return result, key

    def synthesise(self, run):
        self.policy.synthesise(run)
        self.event(run, "SYNTHESIS", str(len(run["findings"])) + " descriptive findings")

    def report(self, run):
        decisions = self.store.records(run["investigation_id"], "decision")
        report = self.policy.build_report(run, decisions)
        record = self.store.record(run["investigation_id"], "report", report, key=report["report_id"])
        run["report_id"] = record["report_id"]
        self.store.record(
            run["investigation_id"],
            "memory",
            {
                "scope_type": "investigation",
                "reference": record["report_id"],
                "source": "research_report",
                "status": "CURRENT",
            },
            scope=run["investigation_id"],
        )
        self.event(run, "REPORT", "Research report persisted", report_id=record["report_id"])
