"""Deterministic synthetic dynamics and event execution. No wall clock or filesystem."""

import hashlib
import json
import numpy as np
from .atlas import regions
from .long_models import CATEGORIES, AcquisitionConfig
from .world import stabilize

VERSION = "2.0.0-longitudinal"
MODALITIES = ("fMRI", "EEG")
STREAMS = (
    "topology",
    "participant",
    "baseline",
    "evolution",
    "process",
    "measurement",
    "drift",
    "missingness",
    "schedule",
    "corruption",
    "intervention",
    "counterfactual",
)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def hash_value(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def rng(seed, stream, *parts):
    raw = hashlib.sha256(canonical([seed, stream, *parts])).digest()
    return np.random.default_rng(int.from_bytes(raw[:16], "little"))


def array_hash(arrays):
    h = hashlib.sha256()
    for name, a in sorted(arrays.items()):
        a = np.ascontiguousarray(a)
        h.update(canonical([name, str(a.dtype), list(a.shape)]))
        h.update(a.tobytes())
    return h.hexdigest()


def world_key(config, demo):
    return "wl-" + hash_value([VERSION, config.model_dump(), demo])[:20]


def participant_id(wid, p):
    return f"{wid}-p{p + 1:02}"


def session_id(wid, p, s):
    return f"{participant_id(wid, p)}-s{s + 1:02}"


def key(p, s, kind):
    return f"p{p + 1:02}_s{s + 1:02}_{kind}"


def initial_population(config):
    n = config.regions
    top = rng(config.seed, "topology")
    support = np.triu(top.random((n, n)) < config.structural_density, 1)
    weights = np.triu(top.uniform(0.2, 1, (n, n)), 1) * support
    structure = weights + weights.T
    result = []
    for p in range(config.participants):
        r = rng(config.seed, "participant", p)
        jitter = r.uniform(1 - config.participant_variation, 1 + config.participant_variation, (n, n))
        s = structure * (jitter + jitter.T) / 2
        a = r.normal(0, 0.12, (n, n)) * (r.random((n, n)) < config.structural_density)
        np.fill_diagonal(a, r.uniform(0.25, 0.5, n))
        a, radius = stabilize(a)
        x = rng(config.seed, "baseline", p).normal(0, config.process_noise, n)
        result.append(
            {
                "structure": s,
                "a": a,
                "x": x,
                "radius": radius,
                "noise_scale": float(
                    r.uniform(1 - config.participant_variation, 1 + config.participant_variation)
                ),
                "measurement_scale": float(
                    r.uniform(1 - config.participant_variation, 1 + config.participant_variation)
                ),
                "response": float(
                    r.uniform(1 - config.participant_variation, 1 + config.participant_variation)
                ),
            }
        )
    return result


def ordered(events):
    return sorted(events, key=lambda e: (e["effective_time"], e["event_priority"], e["event_id"]))


def simulate(wid, config, events, clock):
    """Replay [0, clock). Return researcher truth, observation arrays and public metadata."""
    n = config.regions
    ids = [r.region_id for r in regions()[:n]]
    people = initial_population(config)
    initial_hash = array_hash({str(p): v["x"] for p, v in enumerate(people)})
    total = config.sessions * config.time_steps
    if not 0 <= clock <= total:
        raise ValueError("Clock outside world")
    schedule = {}
    for e in ordered(events):
        schedule.setdefault(e["effective_time"], []).append(e)
    results = {}
    history = []
    truth = {}
    signals = {}
    sessions = {}
    active = [[] for _ in people]
    unavailable = [False for _ in people]
    dropped = [False for _ in people]
    skipped = set()
    flags = {}
    missingness_history = []
    acquisitions = []
    resources = []
    process_noise = {}
    session_configs = {}
    remaining = config.budgets.model_dump()
    initial_budget = remaining.copy()
    acq = []
    for p in range(len(people)):
        acq.append(
            {
                m: AcquisitionConfig(
                    modality=m,
                    noise=config.measurement_noise,
                    drift=config.drift_per_tick,
                    channels=[f"E{i + 1:02}" for i in range(min(n, 8))],
                ).model_dump()
                for m in MODALITIES
            }
        )
    projection = [
        rng(config.seed, "measurement", "projection", p).normal(
            0, 1 / np.sqrt(n), (len(acq[p]["EEG"]["channels"]), n)
        )
        for p in range(len(people))
    ]

    def targets(e):
        return (
            list(range(len(people)))
            if e["target_type"] == "cohort"
            else [p for p in range(len(people)) if participant_id(wid, p) == e["target_id"]]
        )

    def charge(resource, amount, p, s, t, event=None):
        available = remaining[resource]
        ok = available >= amount
        if ok:
            remaining[resource] -= amount
        record = {
            "resource": resource,
            "requested": amount,
            "available": available,
            "deficit": max(0, amount - available),
            "status": "success" if ok else "resource_exhausted",
            "participant_id": participant_id(wid, p),
            "session_index": s + 1,
            "time": t,
            "event_id": event,
        }
        resources.append(record)
        return ok

    def mark(p, s, m, status, reason, mechanism=None):
        flags[(p, s, m)] = {"status": status, "reason": reason, "mechanism": mechanism}

    def config_change(p, m, changes, e, t):
        old = acq[p][m].copy()
        candidate = {**old, **changes, "version": old["version"] + 1}
        new = AcquisitionConfig.model_validate(candidate).model_dump()
        acq[p][m] = new
        acquisitions.append(
            {
                "participant_id": participant_id(wid, p),
                "modality": m,
                "time": t,
                "event_id": e["event_id"],
                "old": old,
                "new": new,
                "reason": e["event_parameters"]["reason"],
            }
        )

    def execute(e, t, s):
        pars = e["event_parameters"]
        typ = e["event_type"]
        ps = targets(e)
        if e.get("depends_on") and results.get(e["depends_on"], {}).get("status") != "executed":
            return {"status": "failed", "reason": "Dependency did not execute"}
        if e["require_available"] and any(dropped[p] or unavailable[p] for p in ps):
            return {"status": "failed", "reason": "Target unavailable"}
        if CATEGORIES[typ] in ("intervention", "negative_control"):
            if any(not charge("experiments", 1, p, s, t, e["event_id"]) for p in ps):
                return {"status": "resource_exhausted", "reason": "Experiment budget exhausted"}
        selected = [ids.index(i) for i in pars["region_ids"]] or list(range(n))
        changed = []
        for p in ps:
            person = people[p]
            mods = MODALITIES if pars["modality"] == "both" else (pars["modality"],)
            if typ in (
                "missing_session",
                "participant_dropout",
                "temporary_unavailable",
                "missing_modality",
                "partial_acquisition",
                "missing_segment",
                "partial_tool_result",
            ):
                missingness_history.append(
                    {
                        "event_id": e["event_id"],
                        "participant_id": participant_id(wid, p),
                        "session_index": pars["session_index"] or s + 1,
                        "modalities": list(mods),
                        "mechanism": pars.get("missingness_mechanism", "MCAR"),
                        "reason": pars["reason"],
                        "start": t,
                        "end": total if typ == "participant_dropout" else t + pars["duration"],
                        "event_type": typ,
                    }
                )
            if typ in ("connectivity_change", "persistent_dynamics", "participant_change") or (
                typ in ("intervention", "negative_control")
                and pars["mechanism"] == "connectivity"
                and (typ != "negative_control" or pars["control"] == "non_target")
            ):
                delta = np.zeros((n, n))
                sources = [ids.index(i) for i in pars.get("source_region_ids", [])]
                if sources:
                    delta[np.ix_(selected, sources)] = pars["magnitude"] * person["response"]
                else:
                    delta[selected, selected] = pars["magnitude"] * person["response"]
                if typ in ("intervention", "negative_control") and not pars["persistent"]:
                    active[p].append({"matrix": delta, "end": t + pars["duration"]})
                else:
                    person["a"], person["radius"] = stabilize(person["a"] + delta)
                changed.append(
                    {"participant_id": participant_id(wid, p), "spectral_radius": person["radius"]}
                )
            elif typ in ("neural_input", "temporary_perturbation", "intervention", "negative_control"):
                if typ != "negative_control" or pars["control"] == "non_target":
                    active[p].append(
                        {
                            "regions": selected,
                            "start": t,
                            "end": total if pars["persistent"] else t + pars["duration"],
                            "magnitude": pars["magnitude"] * person["response"],
                        }
                    )
                changed.append({"participant_id": participant_id(wid, p), "input_end": t + pars["duration"]})
            elif CATEGORIES[typ] == "acquisition":
                for m in mods:
                    old = acq[p][m]
                    if typ == "protocol_change":
                        delta = {"protocol": pars["protocol"]}
                    elif typ == "tr_change":
                        delta = {"interval": int(pars["value"])}
                    elif typ == "resolution_change":
                        delta = {"spatial_resolution_mm": pars["value"]}
                    elif typ == "gain_change":
                        delta = {"gain": pars["value"]}
                    elif typ == "noise_change":
                        delta = {"noise": pars["value"], "channel_noise": pars["channel_noise"]}
                    elif typ == "sensor_drift":
                        delta = {"drift": pars["value"], "gain_drift": pars["gain_drift"]}
                    elif typ == "channel_dropout":
                        delta = {"dropped_channels": sorted(set(old["dropped_channels"] + pars["channels"]))}
                    else:
                        delta = {"protocol": pars["protocol"], "enabled": pars["value"] != 0}
                    config_change(p, m, delta, e, t)
            elif typ == "participant_dropout":
                dropped[p] = True
            elif typ == "temporary_unavailable":
                unavailable[p] = True
                active[p].append({"availability": True, "end": t + pars["duration"]})
            elif typ == "missing_session":
                skipped.add((p, pars["session_index"] - 1 if pars["session_index"] else s))
            elif typ in (
                "missing_modality",
                "partial_acquisition",
                "corrupted_observation",
                "truncated_recording",
                "missing_segment",
                "corrupted_metadata",
                "invalid_configuration",
                "channel_order_mismatch",
                "partial_tool_result",
            ):
                if typ == "partial_tool_result":
                    if not charge("tools", 1, p, s, t, e["event_id"]):
                        return {"status": "resource_exhausted", "reason": "Tool budget exhausted"}
                for m in mods:
                    mark(
                        p,
                        pars["session_index"] - 1 if pars["session_index"] else s,
                        m,
                        typ,
                        pars["reason"],
                        pars.get("missingness_mechanism", "MCAR"),
                    )
                    flags[(p, pars["session_index"] - 1 if pars["session_index"] else s, m)].update(
                        start=t, end=t + pars["duration"]
                    )
                if typ == "partial_tool_result":
                    return {"status": "partial", "reason": typ, "recoverable": pars["recoverable"]}
            elif typ in ("acquisition_exhausted", "storage_exhausted", "processing_exhausted"):
                resource = {
                    "acquisition_exhausted": "acquisition",
                    "storage_exhausted": "storage",
                    "processing_exhausted": "processing",
                }[typ]
                remaining[resource] = 0
                charge(resource, 1, p, s, t, e["event_id"])
            elif typ in ("tool_failure", "timeout"):
                if not charge("tools", 1, p, s, t, e["event_id"]):
                    return {"status": "resource_exhausted", "reason": "Tool budget exhausted"}
                return {"status": "failed", "reason": typ, "recoverable": pars["recoverable"]}
        return {"status": "executed", "changes": changed}

    for t in range(clock):
        s, k = divmod(t, config.time_steps)
        for p in range(len(people)):
            active[p] = [a for a in active[p] if a["end"] > t]
            unavailable[p] = any(a.get("availability") for a in active[p])
        applied = []
        for e in schedule.get(t, []):
            result = execute(e, t, s)
            overlapping = [
                prior["event_id"]
                for prior in applied
                if set(targets(prior)) & set(targets(e))
                and prior["category"] == e["category"]
                and (prior["event_type"] == e["event_type"] or e["category"] == "acquisition")
            ]
            if overlapping:
                result["ordered_after_conflicts"] = overlapping
            applied.append(e)
            results[e["event_id"]] = result
            history.append(
                {
                    "event_id": e["event_id"],
                    "time": t,
                    "event_type": e["event_type"],
                    "category": e["category"],
                    "target_id": e["target_id"],
                    "result": result,
                }
            )
        for p, person in enumerate(people):
            sid = (p, s)
            if k == 0:
                process_noise[p, s] = rng(config.seed, "process", p, s).normal(
                    0, config.process_noise * person["noise_scale"], (config.time_steps, n)
                )
                session_configs[p, s] = {m: acq[p][m].copy() for m in MODALITIES}
                if s:
                    evolution = rng(config.seed, "evolution", p, s).normal(
                        0, config.session_evolution, (n, n)
                    )
                    person["a"], person["radius"] = stabilize(person["a"] + evolution)
                for m in MODALITIES:
                    if (p, s, m) in flags:
                        continue
                    probability = config.dropout_probability
                    if config.missingness == "MAR":
                        probability = min(1, probability * person["measurement_scale"])
                    elif config.missingness == "MNAR":
                        probability = min(1, probability * (1 + abs(float(person["x"][0]))))
                    missing = rng(config.seed, "missingness", p, s, m).random() < probability
                    if missing:
                        mark(p, s, m, "not_acquired", "Simulated missingness", config.missingness)
                        missingness_history.append(
                            {
                                "participant_id": participant_id(wid, p),
                                "session_index": s + 1,
                                "modality": m,
                                "mechanism": config.missingness,
                                "reason": "Simulated missingness",
                                "start": t,
                                "end": t + config.time_steps,
                            }
                        )
                    elif not (dropped[p] or unavailable[p] or sid in skipped):
                        for resource in ("acquisition", "processing", "storage", "observations"):
                            if not charge(resource, 1, p, s, t):
                                mark(p, s, m, "resource_exhausted", resource)
                                break
                truth[key(p, s, "structure")] = person["structure"].copy()
                truth[key(p, s, "effective_start")] = person["a"].copy()
                truth[key(p, s, "activity")] = np.full((n, config.time_steps), np.nan)
                sessions[sid] = {
                    "participant_id": participant_id(wid, p),
                    "session_id": session_id(wid, p, s),
                    "session_index": s + 1,
                    "start": t,
                    "end": t + config.time_steps,
                    "status": "in_progress",
                }
                for m in MODALITIES:
                    width = n if m == "fMRI" else len(acq[p][m]["channels"])
                    signals[key(p, s, m)] = np.full((config.time_steps, width), np.nan, dtype=np.float32)
            u = np.zeros(n)
            effective = person["a"].copy()
            modified = False
            for a in active[p]:
                if "matrix" in a:
                    effective += a["matrix"]
                    modified = True
                elif not a.get("availability"):
                    u[a["regions"]] += a["magnitude"]
            if modified:
                effective, radius = stabilize(effective)
            noise = process_noise[p, s][k]
            person["x"] = effective @ person["x"] + u + noise
            truth[key(p, s, "activity")][:, k] = person["x"]
            truth[key(p, s, "effective")] = effective.copy()
            for m in MODALITIES:
                setting = acq[p][m]
                flag = flags.get((p, s, m))
                blocked = dropped[p] or unavailable[p] or sid in skipped
                if flag:
                    kind = flag["status"]
                    if kind in (
                        "missing_segment",
                        "partial_acquisition",
                        "partial_tool_result",
                        "corrupted_observation",
                    ):
                        blocked = (
                            blocked
                            or flag.get("start", t) <= t < flag.get("end", t + 1)
                            and kind != "corrupted_observation"
                        )
                    elif kind == "truncated_recording":
                        blocked = blocked or t >= flag.get("start", t)
                    elif kind not in ("channel_order_mismatch", "corrupted_metadata"):
                        blocked = True
                if blocked or not setting["enabled"] or k % setting["interval"]:
                    continue
                base = person["x"] if m == "fMRI" else projection[p] @ person["x"]
                nr = rng(config.seed, "measurement", p, s, m, k)
                noise_scale = setting["noise"] * person["measurement_scale"]
                if m == "fMRI":
                    noise_scale *= (3 / setting["spatial_resolution_mm"]) ** 1.5
                else:
                    noise_scale = (
                        np.array(
                            [setting["channel_noise"].get(ch, setting["noise"]) for ch in setting["channels"]]
                        )
                        * person["measurement_scale"]
                    )
                value = (
                    base * setting["gain"] * (1 + setting["gain_drift"] * t)
                    + setting["offset"]
                    + setting["drift"] * t
                    + nr.normal(0, noise_scale, len(base))
                )
                if m == "EEG":
                    for j, ch in enumerate(setting["channels"]):
                        if ch in setting["dropped_channels"]:
                            value[j] = np.nan
                if (
                    flag
                    and flag["status"] == "corrupted_observation"
                    and flag.get("start", t) <= t < flag.get("end", t + 1)
                ):
                    value += rng(config.seed, "corruption", p, s, m, k).normal(0, 5, len(value))
                if flag and flag["status"] == "channel_order_mismatch" and m == "EEG":
                    value = value[::-1]
                signals[key(p, s, m)][k] = value
            if k == config.time_steps - 1:
                rec = sessions[sid]
                rec["status"] = (
                    "dropout" if dropped[p] else "missing" if sid in skipped or unavailable[p] else "complete"
                )
    observations = []
    for (p, s), rec in sessions.items():
        rec["modalities"] = {}
        for m in MODALITIES:
            values = signals[key(p, s, m)]
            valid = np.isfinite(values)
            flag = flags.get((p, s, m))
            status = (
                flag["status"]
                if flag
                else ("not_acquired" if not valid.any() else "complete" if valid.all() else "partial")
            )
            if not session_configs[p, s][m]["enabled"] and not valid.any() and not flag:
                status = "unavailable"
            if flag and flag["status"] in (
                "corrupted_metadata",
                "invalid_configuration",
                "channel_order_mismatch",
            ):
                status = "failed_qc"
            if not valid.any():
                status = "not_acquired" if not flag else status
            rec["modalities"][m] = status
            if valid.any():
                oid = (
                    "sim-"
                    + hash_value(
                        [wid, p, s, m, array_hash({"values": values}), status, session_configs[p, s][m], flag]
                    )[:20]
                )
                observations.append(
                    {
                        "observation_id": oid,
                        "participant_id": participant_id(wid, p),
                        "session_id": session_id(wid, p, s),
                        "session_index": s + 1,
                        "modality": m,
                        "origin": "SIMULATED_OBSERVATION",
                        "status": status,
                        "valid_cells": int(valid.sum()),
                        "shape": list(values.shape),
                        "array_key": key(p, s, m),
                        "region_ids": ids if m == "fMRI" else [],
                        "channel_ids": acq[p][m]["channels"] if m == "EEG" else [],
                        "units": "arbitrary simulation units",
                        "checksum": array_hash({"values": values}),
                        "quality": {
                            "missing_cells": int((~valid).sum()),
                            "integrity": flag or {"status": "unflagged"},
                        },
                        "acquisition_configuration": session_configs[p, s][m],
                        "configuration_changes": [
                            a
                            for a in acquisitions
                            if a["participant_id"] == participant_id(wid, p)
                            and a["modality"] == m
                            and rec["start"] <= a["time"] < rec["end"]
                        ],
                    }
                )
        rec["event_ids"] = [
            h["event_id"]
            for h in history
            if rec["start"] <= h["time"] < rec["end"] and h["target_id"] in (rec["participant_id"], wid)
        ]
    participant_state = [
        {
            "participant_id": participant_id(wid, p),
            "available": not dropped[p] and not unavailable[p],
            "withdrawn": dropped[p],
            "last_observed_session": max(
                [s + 1 for (q, s), r in sessions.items() if q == p and r["status"] == "complete"] or [0]
            ),
            "process_noise_scale": v["noise_scale"],
            "measurement_scale": v["measurement_scale"],
            "intervention_sensitivity": v["response"],
            "spectral_radius": v["radius"],
        }
        for p, v in enumerate(people)
    ]
    meta = {
        "clock": clock,
        "total_ticks": total,
        "sessions": list(sessions.values()),
        "participants": participant_state,
        "history": history,
        "event_results": results,
        "acquisition_history": acquisitions,
        "missingness_history": missingness_history,
        "resources": resources,
        "budgets": {
            k: {"initial": initial_budget[k], "used": initial_budget[k] - v, "remaining": v}
            for k, v in remaining.items()
        },
        "observations": observations,
        "initial_state_hash": initial_hash,
        "final_state_hash": array_hash(
            {f"{p}-{k}": v[k] for p, v in enumerate(people) for k in ("x", "a", "structure")}
        ),
    }
    return meta, truth, signals
