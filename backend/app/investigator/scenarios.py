"""Reference objectives select existing observations at runtime."""

from .contracts import Objective


def scenarios(gateway):
    cat = gateway.catalog()
    obs = [
        o
        for o in cat["observations"]
        if o["version_status"] not in ("STALE", "INVALIDATED", "SUPERSEDED", "WITHDRAWN")
    ]
    real_fmri = sorted(
        (
            o
            for o in obs
            if o["origin"] == "REAL_SOURCE"
            and o["modality"] == "fMRI"
            and "arith" in (o.get("task") or "").lower()
        ),
        key=lambda o: (not bool(o["missing_regions"]), o["observation_id"]),
    )
    eeg = sorted(
        (o for o in obs if o["origin"] == "REAL_SOURCE" and o["modality"] == "EEG"),
        key=lambda o: o["observation_id"],
    )
    groups = {}
    for o in obs:
        if o["origin"] == "SYNTHETIC" and o["modality"] == "fMRI":
            groups.setdefault((o["dataset_id"], o["participant_id"]), []).append(o)

    def missing_sessions(key):
        ds, pid = key
        return [
            s["session_id"]
            for s in cat["sessions"]
            if s.get("dataset_id") == ds
            and s["participant_id"] == pid
            and (
                s.get("quality_status") in ("missing", "dropout", "withdrawn")
                or (s.get("modality_status") or {}).get("fMRI") in ("not_acquired", "unavailable")
            )
        ]

    longitudinal = next(
        (
            sorted(v, key=lambda o: o["session_id"])
            for k, v in sorted(
                groups.items(), key=lambda item: (not bool(missing_sessions(item[0])), item[0])
            )
            if len({o["session_id"] for o in v}) >= 2
        ),
        [],
    )
    out = {}
    for key, title, question, rows, prefs in (
        (
            "A",
            "Real arithmetic fMRI",
            "What regional BOLD relationships are supported in the arithmetic recording?",
            real_fmri[:1],
            ["signal", "functional"],
        ),
        (
            "B",
            "Independent EEG",
            "What sensor-level relationships are supported in the independent EEG recording?",
            eeg[:1],
            ["signal", "functional"],
        ),
        (
            "C",
            "Synthetic longitudinal",
            "How do compatible functional estimates vary across this synthetic participant's sessions?",
            longitudinal[:4],
            ["signal", "functional", "longitudinal"],
        ),
    ):
        if not rows:
            if key == "C":
                out[key] = {
                    "title": title,
                    "available": True,
                    "reason": "A synthetic reference dataset will be prepared on launch.",
                }
                continue
            out[key] = {
                "title": title,
                "available": False,
                "reason": "Required local observations are unavailable",
            }
            continue
        first = rows[0]
        session_ids = {o["session_id"] for o in rows}
        if key == "C":
            session_ids.update(missing_sessions((first["dataset_id"], first["participant_id"])))
        obj = Objective(
            title=title,
            scientific_question=question,
            origin="reference_scenario",
            target_dataset_ids=[first["dataset_id"]],
            target_participant_ids=[first["participant_id"]],
            target_session_ids=sorted(session_ids),
            allowed_modalities=[first["modality"]],
            target_observation_ids=[o["observation_id"] for o in rows],
            analysis_preferences=prefs,
            desired_outputs=prefs,
            analysis_budget=len(rows),
            tool_budget=20 + 12 * len(rows),
            maximum_runtime=1200,
        )
        out[key] = {"title": title, "available": True, "objective": obj.model_dump()}
    return out
