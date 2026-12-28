"""Reference objectives selected from public observations and persisted analyses."""

from ..investigator.contracts import Objective
from ..investigator.scenarios import scenarios as prior_scenarios
from ..reference_data import prepare_longitudinal
from .contracts import BAD


def candidates(gateway, store):
    cat = gateway.catalog()
    groups = {}
    for o in cat["observations"]:
        if o["origin"] == "SYNTHETIC" and o["modality"] == "fMRI" and o["version_status"] not in BAD:
            groups.setdefault((o["dataset_id"], o["participant_id"]), []).append(o)
    crossing = set()
    for run in store.list():
        for c in run.get("comparisons", []):
            vals = [s["value"] for s in c["sessions"]]
            if vals and min(vals) < 0 < max(vals):
                crossing.add((c.get("dataset_id"), c.get("participant_id")))
    groups = {
        k: sorted(v, key=lambda o: o["session_id"])
        for k, v in groups.items()
        if len({o["session_id"] for o in v}) >= 2
    }
    result = {}
    for key, title, question in (
        (
            "A",
            "Biological and acquisition explanations",
            "What could explain the measured longitudinal relationship differences?",
        ),
        (
            "C",
            "Contradiction and revision",
            "Does the estimated relationship retain its sign across sessions?",
        ),
    ):

        def changed(rows):
            return (
                len({str(sorted(o.get("acquisition", {}).items())) for o in rows if o.get("acquisition")}) > 1
            )

        options = sorted(
            groups.items(),
            key=lambda item: (item[0] not in crossing if key == "C" else not changed(item[1]), item[0]),
        )
        if not options:
            result[key] = {
                "title": title,
                "available": True,
                "reason": "Reference observations are prepared on launch.",
            }
            continue
        (ds, pid), rows = options[0]
        rows = rows[:4]
        obj = Objective(
            title=title,
            scientific_question=question,
            target_dataset_ids=[ds],
            target_participant_ids=[pid],
            target_session_ids=[o["session_id"] for o in rows],
            target_observation_ids=[o["observation_id"] for o in rows],
            allowed_modalities=["fMRI"],
            analysis_preferences=["functional", "longitudinal"],
            desired_outputs=["functional", "longitudinal"],
            analysis_budget=len(rows),
            tool_budget=30 + 12 * len(rows),
            maximum_runtime=1200,
            origin="reference_scenario",
        )
        result[key] = {
            "title": title,
            "available": True,
            "objective": obj.model_dump(),
            "recorded_acquisition_change": changed(rows),
        }
    real = prior_scenarios(gateway)["A"]
    result["B"] = {"title": "Real arithmetic fMRI with abstention", "available": real["available"]}
    if real.get("objective"):
        result["B"]["objective"] = real["objective"]
    else:
        result["B"]["reason"] = real.get("reason")
    return result


def prepare(gateway, root):
    prepare_longitudinal(gateway.catalog(), root)
