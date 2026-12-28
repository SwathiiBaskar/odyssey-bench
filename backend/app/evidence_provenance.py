"""Project explicit references from existing records into the evidence graph."""

import json
import sqlite3
from pathlib import Path
from .evidence_schema import N, Relation as R
from .evidence_repository import stable
from .registry import list_datasets


def rows(db, table):
    # Table names are internal constants, never request parameters.
    try:
        return [json.loads(r[0]) for r in db.execute(f"SELECT document FROM {table} ORDER BY id")]
    except sqlite3.OperationalError:
        return []


def ref(kind, id, **extra):
    return {"kind": kind, "id": id, **extra}


def sync(graph):
    with graph.transaction() as db:

        def node(t, r, title, origin, meta=None, version=None):
            return graph.put_node(db, t, r, title, origin, meta, version)

        def edge(a, b, r):
            if a and b:
                graph.edge(db, a, b, r, "Recorded source reference")

        datasets = {d.dataset_id: d.model_dump(mode="json") for d in list_datasets()}
        for d in rows(db, "imports"):
            datasets[d["dataset"]["dataset_id"]] = d["dataset"]
        ds = {}
        for key, d in datasets.items():
            ds[key] = node(
                N.DATASET,
                ref("dataset", key),
                d.get("dataset_name", key),
                "REAL_SOURCE",
                {
                    k: d.get(k)
                    for k in ("version", "doi", "source_repository", "licence", "citation", "source_uri")
                },
            )
        registrations = [
            (d.get("cohort"), d.get("participants", []), "REAL_SOURCE") for d in rows(db, "imports")
        ]
        registrations += [
            (w.get("cohort"), w.get("participants", []), "SYNTHETIC_CONFIGURATION")
            for w in rows(db, "worlds")
        ]
        for cohort, participants, origin in registrations:
            cn = (
                node(
                    N.COHORT,
                    ref("cohort", cohort["cohort_id"]),
                    cohort["cohort_id"],
                    origin,
                    {k: cohort.get(k) for k in ("cohort_name", "cohort_type", "dataset_id")},
                )
                if cohort
                else None
            )
            if cohort:
                edge(cn, ds.get(cohort.get("dataset_id")), R.PART_OF)
            for participant in participants:
                pid = participant["participant_id"]
                pn = node(
                    N.PARTICIPANT,
                    ref("participant", pid),
                    pid,
                    origin,
                    {k: participant.get(k) for k in ("source_participant_id", "dataset_id")},
                )
                edge(pn, cn, R.PART_OF)
                for session in participant.get("sessions", []):
                    sid = session["session_id"]
                    sn = node(
                        N.SESSION,
                        ref("session", sid),
                        sid,
                        origin,
                        {k: session.get(k) for k in ("session_number", "acquisition_protocol")},
                    )
                    edge(sn, pn, R.PART_OF)
        observations = rows(db, "observations") + rows(db, "sim_observations")
        synthetic_worlds = {w["world_id"]: w for w in rows(db, "long_worlds")}
        versions = {}
        for o in observations:
            oid = o["observation_id"]
            sim = oid.startswith("sim-")
            origin = "SYNTHETIC_OBSERVATION" if sim else "REAL_SOURCE"
            did = o.get("dataset_id") or o.get("world_id")
            if did and did not in ds:
                # A simulator world is a source configuration, with privileged fields omitted.
                if sim:
                    world = synthetic_worlds.get(did, {})
                    config = world.get("config", {})
                    ds[did] = node(
                        N.DATASET,
                        ref("synthetic_world", did),
                        did,
                        "SYNTHETIC_CONFIGURATION",
                        {
                            "description": "Synthetic observation source",
                            "world_id": did,
                            "generator_version": world.get("generator_version"),
                            "acquisition_schedule": {
                                k: config.get(k)
                                for k in ("participants", "sessions", "regions", "time_steps")
                            },
                        },
                    )
            pid = o.get("participant_id")
            sid = o.get("session_id")
            cohort = o.get("cohort_id")
            cn = node(N.COHORT, ref("cohort", cohort), cohort, origin) if cohort else None
            pn = node(N.PARTICIPANT, ref("participant", pid), pid, origin) if pid else None
            sn = node(N.SESSION, ref("session", sid), sid, origin) if sid else None
            if cn and pn:
                edge(pn, cn, R.PART_OF)
            if pn and sn:
                edge(sn, pn, R.PART_OF)
            on = node(
                N.OBSERVATION,
                ref("observation", oid),
                oid,
                origin,
                {"modality": o.get("modality"), "checksum": o.get("checksum")},
            )
            vn = node(
                N.OBSERVATION_VERSION,
                ref("observation_version", oid),
                oid + " · recorded",
                origin,
                {
                    "recorded_provenance": {
                        k: (o.get("provenance") or {}).get(k)
                        for k in (
                            "registration",
                            "processing_steps",
                            "software",
                            "file_checksums",
                            "atlas_sha256",
                            "lut_sha256",
                            "template_sha256",
                            "selected_confounds",
                        )
                    },
                    **{
                        k: o.get(k)
                        for k in (
                            "checksum",
                            "modality",
                            "participant_id",
                            "session_id",
                            "atlas_id",
                            "atlas_version",
                            "processing_configuration",
                            "preprocessing_status",
                            "processing_status",
                            "missingness_summary",
                            "quality_metrics",
                            "acquisition_metadata",
                            "acquisition_configuration",
                            "pipeline_version",
                        )
                    },
                },
                o.get("artifact_version") or o.get("pipeline_version") or "1",
            )
            versions[oid] = vn
            quality = o.get("quality_metrics") or o.get("quality")
            if quality:
                qc = node(
                    N.QUALITY_ASSESSMENT,
                    ref("observation_quality", oid),
                    "Quality · " + oid,
                    origin,
                    {
                        "quality": quality,
                        "participant_id": pid,
                        "session_id": sid,
                        "modality": o.get("modality"),
                    },
                )
                edge(qc, vn, R.DERIVED_FROM)
            acquisition = o.get("acquisition_configuration") or o.get("processing_configuration")
            if acquisition:
                cfg = node(
                    N.PROCESSING_OPERATION,
                    ref("observation_configuration", oid),
                    "Acquisition · " + oid,
                    origin,
                    {"configuration": acquisition, "pipeline_version": o.get("pipeline_version")},
                )
                edge(vn, cfg, R.USES_CONFIGURATION)
            edge(vn, on, R.DERIVED_FROM)
            edge(vn, pn, R.OBSERVED_IN)
            edge(vn, sn, R.OBSERVED_IN)
            edge(on, ds.get(did), R.HAS_SOURCE)
            for f in o.get("source_files", []):
                checksum = f.get("sha256")
                if not checksum:
                    continue
                fn = node(
                    N.SOURCE_FILE,
                    ref("source_file", checksum, path=f.get("path")),
                    Path(f.get("path", "")).name,
                    origin,
                    {"sha256": checksum, "path": f.get("path"), "relative_path": f.get("relative_path")},
                )
                edge(on, fn, R.HAS_SOURCE)
                if did in ds:
                    edge(fn, ds[did], R.HAS_SOURCE)
            if sim and did in ds:
                edge(vn, ds[did], R.HAS_SOURCE)
        for o in observations:
            parent = (o.get("provenance") or {}).get("parent_observation_id") or o.get(
                "parent_observation_id"
            )
            if parent in versions:
                edge(versions[o["observation_id"]], versions[parent], R.DERIVED_FROM)
        for run in rows(db, "analysis_runs"):
            if not run.get("status", "").startswith("COMPLETED"):
                continue
            rid = run["analysis_run_id"]
            rn = node(
                N.ANALYSIS_RUN,
                ref("analysis_run", rid),
                rid,
                "DERIVED_ESTIMATE",
                {
                    k: run.get(k)
                    for k in (
                        "input_observation_ids",
                        "configuration",
                        "method_version",
                        "software",
                        "atlas_id",
                        "atlas_version",
                        "modality",
                        "participant_id",
                        "session_id",
                        "status",
                        "source_checksum",
                        "processing",
                        "functional",
                        "effective",
                    )
                },
            )
            cfg = node(
                N.PROCESSING_OPERATION,
                ref("analysis_configuration", rid),
                "Configuration · " + rid,
                "DERIVED_ESTIMATE",
                {k: run.get(k) for k in ("configuration", "method_version", "software")},
            )
            edge(rn, cfg, R.USES_CONFIGURATION)
            for oid in run["input_observation_ids"]:
                edge(rn, versions.get(oid), R.DEPENDS_ON)
            inputs = [versions[oid] for oid in run["input_observation_ids"] if oid in versions]
            if any(graph.node(db, v)["status"] in ("SUPERSEDED", "INVALIDATED", "STALE") for v in inputs):
                graph.state(db, rn, "STALE", "Recorded input is obsolete", "SYSTEM")
            stale = graph.node(db, rn)["status"] == "STALE"
            for name, sha in run.get("artifacts", {}).items():
                if name == "quality.npz":
                    typ = N.QUALITY_ASSESSMENT
                else:
                    typ = N.ANALYSIS_RESULT
                result = node(
                    typ,
                    ref("analysis_artifact", rid, artifact=name),
                    name + " · " + rid,
                    "DERIVED_ESTIMATE",
                    {
                        "analysis_run_id": rid,
                        "artifact": name,
                        "sha256": sha,
                        "modality": run["modality"],
                        "status": run["status"],
                    },
                )
                edge(result, rn, R.GENERATED_BY)
                edge(result, rn, R.DEPENDS_ON)
                if stale:
                    graph.state(db, result, "STALE", "Producing run is stale", "SYSTEM")
            un = node(
                N.UNCERTAINTY_REPORT,
                ref("analysis_uncertainty", rid),
                "Uncertainty · " + rid,
                "DERIVED_ESTIMATE",
                run.get("uncertainty", {}),
            )
            edge(un, rn, R.GENERATED_BY)
            edge(un, rn, R.DEPENDS_ON)
            if stale:
                graph.state(db, un, "STALE", "Producing run is stale", "SYSTEM")

        def event_configuration(en, event, wid):
            params = event.get("event_parameters") or {}
            cfg = node(
                N.PROCESSING_OPERATION,
                ref("simulation_event", event["event_id"], world_id=wid),
                "Event configuration · " + event["event_id"],
                "SYNTHETIC_CONFIGURATION",
                {
                    "scheduled_time": event.get("scheduled_time"),
                    "parameters": {
                        k: params[k]
                        for k in (
                            "region_ids",
                            "source_region_ids",
                            "modality",
                            "magnitude",
                            "duration",
                            "value",
                            "protocol",
                            "session_index",
                            "control",
                            "persistent",
                        )
                        if k in params
                    },
                },
            )
            edge(en, cfg, R.USES_CONFIGURATION)

        for world in rows(db, "long_worlds"):
            for e in world.get("events", []):
                typ = (
                    N.INTERVENTION
                    if e["event_type"] == "intervention"
                    else N.NEGATIVE_CONTROL
                    if e["event_type"] == "negative_control"
                    else N.SIMULATION_EVENT
                )
                en = node(
                    typ,
                    ref("simulation_event", e["event_id"], world_id=world["world_id"]),
                    e["event_type"],
                    "SYNTHETIC_OBSERVATION",
                    {
                        k: e.get(k)
                        for k in ("event_type", "category", "target_id", "effective_time", "execution_status")
                    },
                )
                event_configuration(en, e, world["world_id"])
                target = stable("eg", N.PARTICIPANT, ref("participant", e.get("target_id")))
                if (
                    typ in (N.INTERVENTION, N.NEGATIVE_CONTROL)
                    and db.execute("SELECT 1 FROM eg_nodes WHERE id=?", (target,)).fetchone()
                ):
                    edge(en, target, R.INTERVENED_ON)
        for comp in rows(db, "long_comparisons"):
            control = comp.get("control_event") or {}
            if control.get("event_id"):
                cn = node(
                    N.NEGATIVE_CONTROL,
                    ref("simulation_event", control["event_id"], world_id=comp["world_id"]),
                    "negative_control",
                    "SYNTHETIC_OBSERVATION",
                    {
                        k: control.get(k)
                        for k in ("event_type", "category", "target_id", "effective_time", "execution_status")
                    },
                )
                event_configuration(cn, control, comp["world_id"])
            out = node(
                N.EXPERIMENTAL_OUTCOME,
                ref("experimental_comparison", comp["comparison_id"]),
                comp["comparison_id"],
                "SYNTHETIC_OBSERVATION",
                {
                    k: comp.get(k)
                    for k in (
                        "participant_id",
                        "region_ids",
                        "status",
                        "checksum",
                        "observation_ids",
                        "intervention_id",
                        "matched_random_streams",
                    )
                },
            )
            for oid in comp.get("observation_ids", {}).values():
                edge(out, versions.get(oid), R.DEPENDS_ON)
            for event, typ in (
                (comp.get("intervention_id"), N.INTERVENTION),
                ((comp.get("control_event") or {}).get("event_id"), N.NEGATIVE_CONTROL),
            ):
                if event:
                    matches = db.execute(
                        "SELECT id FROM eg_nodes WHERE type=? AND ref LIKE ?", (typ, '%"' + event + '"%')
                    ).fetchall()
                    for m in matches:
                        edge(out, m["id"], R.RESPONDED_TO)
    return {"observations": len(observations)}
