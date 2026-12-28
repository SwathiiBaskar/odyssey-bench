"""Scientific synthesis and report construction for the reference investigator."""

import hashlib
from . import policy
from .contracts import Objective, Finding, ResearchReport
from .store import uid
from ..analysis_service import checksum
from ..observations import now


def synthesise(run):
    findings = []
    for oid, result in run["analysis_results"].items():
        rid = result["analysis_run_id"]
        if rid not in run["provenance"] or rid not in run["evidence"]:
            policy.warn(run, "Current evidence and provenance were not established: " + rid)
            continue
        if result["status"] not in ("COMPLETED", "COMPLETED_WITH_WARNINGS") or not result.get("artifacts"):
            policy.warn(run, "Analysis is not usable: " + rid)
            continue
        functional = result.get("functional") or {}
        effective = result.get("effective") or {}
        latent = result.get("latent") or {}
        method = functional.get("method")
        estimation = functional.get("status", "NOT_ESTIMABLE")
        pair = result.get("strongest_pair") if functional.get("status") == "COMPLETED" else None
        obs = run["quality"].get(oid, {})
        if pair:
            statement = (
                "The strongest finite first-window "
                + str(functional.get("method"))
                + " relationship was between "
                + " and ".join(pair["nodes"])
                + " (estimate "
                + format(pair["value"], ".3f")
                + ")."
            )
        elif result.get("artifacts", {}).get("latent.npz") and latent.get("status") == "EXPLORATORY":
            statement = (
                "An exploratory regional state estimate is available under the recorded model assumptions."
            )
            method, estimation = latent.get("method"), latent["status"]
        elif result.get("artifacts", {}).get("effective.npz"):
            statement = (
                "An exploratory directed predictive estimate is available; it does not establish causation."
            )
            method, estimation = effective.get("method"), effective.get("status", "EXPLORATORY")
        elif result.get("artifacts", {}).get("signals.npz"):
            statement = (
                "Processed "
                + result["modality"]
                + " measurements are available; no estimable functional pair was established."
            )
        else:
            continue
        ev = run["evidence"].get(rid, {})
        findings.append(
            Finding(
                finding_id=uid("finding"),
                statement=statement,
                observation_id=oid,
                analysis_run_id=rid,
                evidence_id=ev.get("evidence_id"),
                provenance_node_id=ev.get("source_node_id"),
                origin=obs.get("origin", "UNKNOWN"),
                modality=result["modality"],
                task=result.get("task"),
                method=method,
                estimation_status=estimation,
                quality_warnings=result.get("quality", {}).get("warnings", []),
                uncertainty=run["uncertainties"].get(rid, {}),
                values={"strongest_pair": pair} if pair else {},
            ).model_dump()
        )
        findings[-1]["participant_id"] = result.get("participant_id")
        findings[-1]["session_id"] = result.get("session_id")
        findings[-1]["dataset_id"] = result.get("dataset_id")
    run["findings"] = findings
    obj = run["objective"]
    if not findings:
        run["stop_reason"] = run["stop_reason"] or "No usable scientific output"
    if "functional" in obj["desired_outputs"] and not any(
        f["estimation_status"] == "COMPLETED" for f in findings
    ):
        policy.warn(run, "Requested functional connectivity was not estimable.")
    for output in ("effective", "latent"):
        if output in obj["desired_outputs"]:
            statuses = [
                (r.get(output) or {}).get("status", "NOT_ESTIMABLE") for r in run["analysis_results"].values()
            ]
            if not any(s != "NOT_ESTIMABLE" for s in statuses):
                policy.warn(run, "Requested " + output + " estimation was unavailable.")
            elif any("EXPLORATORY" in s for s in statuses):
                policy.warn(run, output.capitalize() + " estimates are exploratory.")
    if "longitudinal" in obj["desired_outputs"] or "longitudinal" in obj["analysis_preferences"]:
        run["comparisons"] = compare(run)
        if not run["comparisons"]:
            policy.warn(run, "No compatible multi-session functional estimates were available.")
    for oid in obj["target_session_ids"]:
        if not any(f["session_id"] == oid for f in findings):
            policy.warn(run, "No usable result for requested session " + oid)


def compare(run):
    groups = {}
    for oid, result in run["analysis_results"].items():
        if (
            result["analysis_run_id"] not in run["evidence"]
            or result["analysis_run_id"] not in run["provenance"]
        ):
            continue
        if result.get("functional", {}).get("status") != "COMPLETED":
            continue
        key = (
            result.get("participant_id"),
            result.get("modality"),
            result.get("dataset_id"),
            result.get("task"),
            result.get("time_unit"),
            result.get("input_step"),
            result["functional"].get("method"),
            checksum(result.get("configuration", {})),
        )
        groups.setdefault(key, []).append(result)
    comparisons = []
    for key, rows in groups.items():
        by_session = {}
        for row in sorted(rows, key=lambda x: x["analysis_run_id"]):
            by_session.setdefault(row.get("session_id"), row)
        rows = sorted(by_session.values(), key=lambda x: x.get("session_id") or "")
        if len({r.get("session_id") for r in rows}) < 2:
            continue
        maps = [{tuple(p["nodes"]): p["value"] for p in r.get("pairs", [])} for r in rows]
        common = set.intersection(*(set(m) for m in maps))
        if not common:
            continue
        pair = sorted(common)[0]
        comparisons.append(
            {
                "participant_id": key[0],
                "modality": key[1],
                "dataset_id": key[2],
                "method": key[6],
                "nodes": list(pair),
                "sessions": [
                    {
                        "session_id": r["session_id"],
                        "analysis_run_id": r["analysis_run_id"],
                        "value": m[pair],
                    }
                    for r, m in zip(rows, maps)
                ],
                "interpretation": "Descriptive estimates of the same pair; no change significance test.",
            }
        )
    return comparisons


def build_report(run, decisions):
    findings = run["findings"]
    status = (
        "BLOCKED"
        if not findings
        else "COMPLETED_WITH_WARNINGS"
        if run["warnings"] or run["stop_reason"]
        else "COMPLETED"
    )

    report = ResearchReport(
        report_id="report-" + hashlib.sha256(run["investigation_id"].encode()).hexdigest()[:32],
        investigation_id=run["investigation_id"],
        created_at=now(),
        objective=Objective.model_validate(run["objective"]),
        status=status,
        population=[
            {"participant_id": p}
            for p in sorted({f["participant_id"] for f in findings if f.get("participant_id")})
        ],
        data_sources=[
            {
                k: f.get(k)
                for k in ("observation_id", "dataset_id", "origin", "modality", "task", "session_id")
            }
            for f in findings
        ],
        quality_findings=[
            {
                "observation_id": oid,
                "valid_fraction": q.get("valid_fraction"),
                "missing_regions": q.get("missing_regions", []),
                "unusable_nodes": q.get("unusable_nodes", []),
                "node_coverage": q.get("node_coverage", []),
            }
            for oid, q in run["quality"].items()
        ],
        analyses=[
            {
                k: r.get(k)
                for k in (
                    "analysis_run_id",
                    "status",
                    "modality",
                    "method_version",
                    "configuration",
                    "source_checksum",
                    "functional",
                    "effective",
                    "latent",
                )
            }
            for r in run["analysis_results"].values()
        ],
        findings=[
            Finding.model_validate({k: v for k, v in f.items() if k in Finding.model_fields})
            for f in findings
        ],
        uncertainty=[str(v) for v in run["uncertainties"].values()],
        limitations=run["warnings"]
        + [
            "Descriptive estimates do not establish causation.",
            "Real fMRI and independent EEG sources are not assumed to share participants.",
        ],
        evidence_references=[f["evidence_id"] for f in findings if f.get("evidence_id")],
        provenance_references=[f["provenance_node_id"] for f in findings if f.get("provenance_node_id")],
        unresolved_questions=run["warnings"],
        decision_references=[d["record_id"] for d in decisions],
        plan_versions=list(range(1, len(run["plan_versions"]) + 1)),
        budgets=run["budgets"],
        termination_reason=run["stop_reason"] or "Scientific coverage assessed",
        policy_version=policy.POLICY,
        reproducibility={
            "seed": run["objective"]["investigation_seed"],
            "policy": policy.POLICY,
            "lineage": run["lineage"],
            "comparisons": run.get("comparisons", []),
        },
        reasoning=run.get("reasoning", {}),
        checksum="pending",
    ).model_dump()
    report["checksum"] = checksum({k: v for k, v in report.items() if k != "checksum"})
    return report
