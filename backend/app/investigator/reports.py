"""Human-readable export of the persisted report."""

import json


def markdown(report):
    lines = [
        "# " + report["objective"]["title"],
        "",
        "**Status:** " + report["status"],
        "",
        "## Research question",
        "",
        report["objective"]["scientific_question"],
        "",
        "## Population and sources",
        "",
    ]
    for source in report["data_sources"]:
        lines.append(
            "- "
            + ", ".join(
                str(source.get(k) or "unspecified")
                for k in ("observation_id", "dataset_id", "session_id", "modality", "origin", "task")
            )
        )
    lines += ["", "## Quality", ""]
    for item in report["quality_findings"]:
        lines.append(
            "- "
            + item["observation_id"]
            + ": valid fraction "
            + str(item.get("valid_fraction"))
            + "; missing regions "
            + str(item.get("missing_regions", []))
        )
    lines += ["", "## Findings", ""]
    for f in report["findings"]:
        lines += [
            "- " + f["statement"] + " (" + f["analysis_run_id"] + ")",
            "  - Evidence: " + str(f.get("evidence_id") or "unavailable"),
        ]
    if report.get("reasoning"):
        lines += ["", "## Scientific reasoning", "", "Hypothesis set: " + report["reasoning"]["set_id"],
                  "", "Comparison: " + report["reasoning"]["outcome"]]
    comparisons = report["reproducibility"].get("comparisons", [])
    if comparisons:
        lines += ["", "## Longitudinal comparisons", ""]
        for comparison in comparisons:
            lines.append("- " + comparison["method"] + " · " + " / ".join(comparison["nodes"]))
            for session in comparison["sessions"]:
                lines.append(
                    "  - "
                    + session["session_id"]
                    + " · "
                    + format(session["value"], ".4f")
                    + " ("
                    + session["analysis_run_id"]
                    + ")"
                )
            lines.append("  - " + comparison["interpretation"])
    for title, key in (
        ("Analyses", "analyses"),
        ("Uncertainty", "uncertainty"),
        ("Limitations", "limitations"),
        ("Evidence references", "evidence_references"),
        ("Provenance references", "provenance_references"),
        ("Unresolved questions", "unresolved_questions"),
    ):
        lines += ["", "## " + title, ""]
        for item in report[key]:
            lines.append("- " + (json.dumps(item, sort_keys=True) if isinstance(item, dict) else str(item)))
    lines += [
        "",
        "## Reproducibility",
        "",
        "Policy: " + report["policy_version"],
        "",
        "Checksum: " + report["checksum"],
        "",
        "Termination: " + report["termination_reason"],
        "",
        "\u0060\u0060\u0060json",
        json.dumps(report["reproducibility"], indent=2, sort_keys=True),
        "\u0060\u0060\u0060",
    ]
    return "\n".join(lines) + "\n"
