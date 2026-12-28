"""Evidence-grounded reasoning over investigator artifacts and the existing graph."""

import json
import math
from statistics import NormalDist
from itertools import combinations
from ..evidence_repository import Graph, GraphError, Conflict, stable, dump, reachable
from ..evidence_schema import N, Relation as R, KnowledgeInput
from ..evidence_knowledge import add_version, current
from ..evidence_routes import ancestry
from ..observations import now
from .contracts import POLICY, BAD, Prediction, Assessment, RevisionRequest, ReasoningPolicy, BayesianRequest

SCHEMA = """
CREATE TABLE IF NOT EXISTS reasoning_sets(
 id TEXT PRIMARY KEY, investigation TEXT NOT NULL, fingerprint TEXT NOT NULL UNIQUE,
 created TEXT NOT NULL, doc TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS reasoning_investigation ON reasoning_sets(investigation,created);
CREATE TABLE IF NOT EXISTS reasoning_records(
 id TEXT PRIMARY KEY, set_id TEXT NOT NULL REFERENCES reasoning_sets(id),
 kind TEXT NOT NULL, hypothesis_version TEXT REFERENCES eg_nodes(id),
 evidence_id TEXT REFERENCES eg_nodes(id), doc TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS reasoning_kind ON reasoning_records(set_id,kind);
"""


def initialize(db):
    # executescript commits implicitly, so use individual statements inside the graph transaction.
    for statement in SCHEMA.split(";"):
        if statement.strip():
            db.execute(statement)


def read_set(db, sid):
    row = db.execute("SELECT doc FROM reasoning_sets WHERE id=?", (sid,)).fetchone()
    if not row:
        raise GraphError("Unknown hypothesis set")
    doc = json.loads(row[0])
    doc["records"] = [
        json.loads(r[0])
        for r in db.execute("SELECT doc FROM reasoning_records WHERE set_id=? ORDER BY rowid", (sid,))
    ]
    evidence_ids = {r["evidence_id"] for r in doc["records"] if r.get("evidence_id")}
    obsolete = []
    for eid in sorted(evidence_ids):
        row = db.execute("SELECT status FROM eg_states WHERE id=?", (eid,)).fetchone()
        if not row or row[0] in BAD:
            obsolete.append(eid)
    doc["freshness"] = {
        "status": "REQUIRES_REASSESSMENT" if obsolete else "CURRENT",
        "obsolete_evidence": obsolete,
    }
    return doc


def record(db, sid, kind, payload, version=None, evidence=None):
    rid = (
        payload.get("assessment_id")
        or payload.get("prediction_id")
        or stable("reason", sid, kind, version, evidence, payload)
    )
    header = json.loads(db.execute("SELECT doc FROM reasoning_sets WHERE id=?", (sid,)).fetchone()[0])
    item = {
        **payload,
        "record_id": rid,
        "kind": kind,
        "set_id": sid,
        "investigation_id": header["investigation_id"],
        "policy_version": POLICY,
        "created_at": now(),
    }
    db.execute(
        "INSERT OR IGNORE INTO reasoning_records VALUES (?,?,?,?,?,?)",
        (rid, sid, kind, version, evidence, dump(item)),
    )
    return item


def source_context(g, db, run):
    sources = []
    finding_runs = {f["analysis_run_id"] for f in run.get("findings", [])}
    for oid, result in sorted(run.get("analysis_results", {}).items()):
        rid = result["analysis_run_id"]
        if rid not in finding_runs:
            continue
        ev = run.get("evidence", {}).get(rid, {}).get("evidence_id")
        if not ev:
            continue
        node = g.node(db, ev)
        meta = node["metadata"]
        if node["node_type"] != N.EVIDENCE or node["status"] in BAD:
            continue
        if rid not in meta.get("analysis_run_ids", []):
            raise GraphError("Evidence does not reference the analysis")
        paths = reachable(db, ev, ("DERIVED_FROM", "DEPENDS_ON", "GENERATED_BY", "HAS_SOURCE"))
        if any(g.node(db, p)["status"] in BAD for p in paths):
            continue
        q = run.get("quality", {}).get(oid, {})
        obs = next((o for o in run["catalog"]["observations"] if o["observation_id"] == oid), {})
        sources.append(
            {
                "observation_id": oid,
                "analysis_run_id": rid,
                "evidence_id": ev,
                "evidence_version": node["version"],
                "participant_id": result.get("participant_id"),
                "session_id": result.get("session_id"),
                "dataset_id": result.get("dataset_id"),
                "modality": result.get("modality"),
                "task": result.get("task"),
                "origin": obs.get("origin"),
                "acquisition": obs.get("acquisition", {}),
                "quality": {
                    "valid_fraction": q.get("valid_fraction"),
                    "missing_regions": q.get("missing_regions", []),
                    "unusable_nodes": q.get("unusable_nodes", []),
                    "nodes": result.get("quality", {}).get("nodes", []),
                    "warnings": result.get("quality", {}).get("warnings", []),
                },
                "uncertainty": run.get("uncertainties", {}).get(rid, {}),
                "method": result.get("functional", {}).get("method"),
                "analysis_configuration": result.get("configuration", {}),
                "time_unit": result.get("time_unit"),
                "input_step": result.get("input_step"),
                "pairs": result.get("pairs", [])
                if result.get("functional", {}).get("status") == "COMPLETED"
                else [],
                "ancestry": ancestry(g, db, ev),
            }
        )
    return sources


def dependence(a, b):
    aa, bb = a.get("ancestry", {}), b.get("ancestry", {})
    shared = {
        k: sorted(set(aa.get(k, [])) & set(bb.get(k, [])))
        for k in ("files", "observations", "sessions", "runs")
    }
    if a["observation_id"] == b["observation_id"] or shared["files"] or shared["observations"]:
        kind = "DIRECTLY_DEPENDENT"
    elif a.get("participant_id") and a.get("participant_id") == b.get("participant_id"):
        kind = "STRONGLY_OVERLAPPING" if a.get("session_id") == b.get("session_id") else "PARTIALLY_DEPENDENT"
    elif a.get("dataset_id") and a.get("dataset_id") == b.get("dataset_id"):
        kind = "PARTIALLY_DEPENDENT"
    elif aa.get("observations") and bb.get("observations"):
        kind = "POTENTIALLY_INDEPENDENT"
    else:
        kind = "INDEPENDENCE_NOT_ESTABLISHED"
    return {
        "classification": kind,
        "shared": shared,
        "basis": "Recorded ancestry, participant and dataset; disjoint records do not prove independence.",
    }


def choose_pair(sources):
    maps = [{tuple(p["nodes"]): p for p in s["pairs"]} for s in sources]
    if not maps:
        return (), []
    common = set.intersection(*(set(m) for m in maps))
    if not common:
        return (), []

    def priority(pair):
        vals = [m[pair]["value"] for m in maps]
        return (min(vals) < 0 < max(vals), max(vals) - min(vals), max(abs(v) for v in vals), pair)

    pair = max(common, key=priority)
    return pair, [m[pair] for m in maps]


def assess(h, source, prediction, relevant=True, policy=None):
    policy = policy or ReasoningPolicy()
    q = source["quality"]
    nodes = set(h.get("pair", []))
    samples = [n.get("valid_samples") for n in q.get("nodes", []) if n.get("id") in nodes]
    quality_ok = (
        q.get("valid_fraction") is not None
        and q["valid_fraction"] >= policy.minimum_valid_fraction
        and not nodes.intersection(q.get("unusable_nodes", []))
        and len(samples) == len(nodes)
        and all(n is not None and n >= policy.minimum_samples for n in samples)
    )
    actual = prediction.actual
    has_interval = bool(
        actual and all(p.get("low") is not None and p.get("high") is not None for p in actual)
    )
    relation = "INDETERMINATE"
    explanation = "The available measurement cannot distinguish this explanation from alternatives."
    if not relevant:
        relation, explanation = "IRRELEVANT", "Participant, modality or session scope does not match."
    elif not quality_ok:
        explanation = "Incomplete measurement coverage limits interpretation; poor quality is not contradictory evidence."
    elif h["hypothesis_type"] == "DIRECTIONAL_ESTIMATE" and actual:
        v = actual[0]["value"]
        match = v > 0 if prediction.direction == "positive" else v < 0
        if v != 0:
            relation = "SUPPORTS" if match else "CONTRADICTS"
            explanation = (
                "The computed first-window point estimate "
                + ("matches" if match else "opposes")
                + " the predicted sign. This is a descriptive sign comparison."
            )
    elif h["hypothesis_type"] == "ACQUISITION_CHANGE" and source.get("acquisition"):
        relation = "QUALIFIES"
        explanation = (
            "Recorded acquisition settings constrain interpretation. Constant positive scaling alone "
            "leaves Pearson correlation unchanged; effects through noise or processing require separate evidence."
        )
    elif h["hypothesis_type"] == "QUALITY_EFFECT" and q.get("warnings"):
        relation = "QUALIFIES"
        explanation = (
            "Quality flags identify possible measurement limitations without establishing artifact causation."
        )
    elif actual:
        relation = "QUALIFIES"
        explanation = "The measured association is compatible with this explanation and alternatives."
    aid = stable("assessment", h["version"], source["evidence_id"], relation, POLICY)
    return Assessment(
        assessment_id=aid,
        hypothesis_id=h["id"],
        hypothesis_version_id=h["version"],
        evidence_id=source["evidence_id"],
        evidence_version=str(source["evidence_version"]),
        relationship=relation,
        relevance="RELEVANT" if relevant else "MISMATCH",
        scope_compatibility="MATCHED" if relevant else "INCOMPATIBLE",
        measurement_quality=q,
        statistical_support={
            "interval_available": has_interval,
            "actual": actual,
            "interpretation": "Point estimates are exploratory; intervals do not establish causal effects.",
        },
        model_adequacy="Not independently validated",
        dependence={"ancestry": source["ancestry"]},
        limitations=[
            "Observational association cannot establish causation.",
            "Selection of the pair is exploratory.",
        ],
        explanation=explanation,
    )


def generate(run, root=None, policy=None):
    policy = policy or ReasoningPolicy()
    g = Graph(root)
    # Sync only existing scientific records; projection below never accesses simulator truth.
    from ..evidence_provenance import sync

    sync(g)
    with g.transaction() as db:
        initialize(db)
        sources = source_context(g, db, run)
        rid = run["investigation_id"]
        fingerprint = stable(
            "fingerprint",
            rid,
            policy.model_dump(),
            [{k: v for k, v in s.items() if k != "ancestry"} for s in sources],
        )
        found = db.execute("SELECT id FROM reasoning_sets WHERE fingerprint=?", (fingerprint,)).fetchone()
        if found:
            return read_set(db, found[0])
        sid = stable("set", fingerprint)
        previous = db.execute(
            "SELECT id FROM reasoning_sets WHERE investigation=? ORDER BY created DESC LIMIT 1", (rid,)
        ).fetchone()
        header = {
            "set_id": sid,
            "investigation_id": rid,
            "objective": run["objective"],
            "policy_version": POLICY,
            "policy_configuration": policy.model_dump(),
            "created_at": now(),
            "previous_set_id": previous[0] if previous else None,
            "scope": [
                {
                    k: s.get(k)
                    for k in (
                        "observation_id",
                        "analysis_run_id",
                        "evidence_id",
                        "participant_id",
                        "session_id",
                        "modality",
                        "origin",
                    )
                }
                for s in sources
            ],
            "generation_method": "deterministic scoped templates",
            "mutually_exclusive": False,
        }
        db.execute(
            "INSERT INTO reasoning_sets VALUES (?,?,?,?,?)",
            (sid, rid, fingerprint, header["created_at"], dump(header)),
        )
        # Separate participants, datasets, modalities, tasks and methods before longitudinal reasoning.
        groups = {}
        for s in sources:
            key = tuple(
                s.get(k)
                for k in (
                    "dataset_id",
                    "participant_id",
                    "modality",
                    "task",
                    "method",
                    "time_unit",
                    "input_step",
                )
            ) + (dump(s["analysis_configuration"]),)
            groups.setdefault(key, []).append(s)
        for group in groups.values():
            group.sort(key=lambda s: s.get("session_id") or "")
            pair, values = choose_pair(group)
            if not pair:
                continue
            sessions = {s.get("session_id") for s in group}
            first_value = values[0]["value"]
            kinds = []
            if first_value != 0:
                kinds.append(
                    (
                        "DIRECTIONAL_ESTIMATE",
                        "The estimated relationship has the same "
                        + ("positive" if first_value > 0 else "negative")
                        + " sign in the scoped recordings.",
                        "positive" if first_value > 0 else "negative",
                    )
                )
            if len(sessions) > 1:
                kinds.append(
                    (
                        "BIOLOGICAL_CHANGE",
                        "A change in the underlying relationship may contribute to the observed session differences.",
                        "change",
                    )
                )
                configs = [s.get("acquisition", {}) for s in group]
                if len({dump(c) for c in configs if c}) > 1:
                    kinds.append(
                        (
                            "ACQUISITION_CHANGE",
                            "Recorded acquisition differences may contribute to the measured session differences.",
                            "change",
                        )
                    )
            if any(s["quality"].get("warnings") or s["quality"].get("missing_regions") for s in group):
                kinds.append(
                    (
                        "QUALITY_EFFECT",
                        "Measurement quality or unmodelled conditions may contribute to the observed relationship.",
                        "quality",
                    )
                )
            kinds.append(
                (
                    "ALTERNATIVE_INPUT",
                    "Common task or unmeasured inputs may contribute to the observed relationship.",
                    "common input",
                )
            )
            for kind, statement, direction in kinds:
                hid = stable("hyp", sid, kind, pair, group[0]["observation_id"])
                rootid = g.put_node(
                    db,
                    N.HYPOTHESIS,
                    {"kind": "knowledge", "id": hid},
                    kind,
                    "SCIENTIFIC_INTERPRETATION",
                    {"knowledge_id": hid},
                    actor="FUTURE_AGENT",
                )
                content = KnowledgeInput(
                    label=kind,
                    text=statement,
                    hypothesis_type=kind,
                    participant_ids=[group[0]["participant_id"]] if group[0].get("participant_id") else [],
                    regions=list(pair) if group[0]["modality"] == "fMRI" else [],
                    modality=group[0]["modality"],
                    temporal_scope="selected recordings",
                    predicted_relationship=" / ".join(pair),
                    predicted_direction=direction,
                    assumptions=["Comparable estimator and measurement scope"],
                    limitations=["Observational and exploratory"],
                    falsification_conditions=[
                        "A compatible estimate with the opposite sign contradicts the directional proposition."
                        if kind == "DIRECTIONAL_ESTIMATE"
                        else "Requires discriminating measurements or controls."
                    ],
                    actor="FUTURE_AGENT",
                )
                version = add_version(
                    g, db, rootid, N.HYPOTHESIS_VERSION, content, 1, "Grounded candidate", None, []
                )
                g.state(db, version, "OPEN", "Candidate generated", "FUTURE_AGENT")
                h = {
                    "id": rootid,
                    "version": version,
                    "hypothesis_type": kind,
                    "statement": statement,
                    "pair": list(pair),
                    "direction": direction,
                    "scope": [s["observation_id"] for s in group],
                    "motivation": [s["evidence_id"] for s in group],
                    "assumptions": content.assumptions,
                }
                record(db, sid, "hypothesis", h, version)
                directional_assessments = []
                for index, (s, value) in enumerate(zip(group, values)):
                    observed = value["value"]
                    status = (
                        (
                            "CONFIRMED"
                            if (observed > 0 if direction == "positive" else observed < 0)
                            else "CONTRADICTED"
                            if observed != 0
                            else "UNOBSERVED"
                        )
                        if kind == "DIRECTIONAL_ESTIMATE"
                        else "NOT_TESTABLE"
                    )
                    expected = {
                        "DIRECTIONAL_ESTIMATE": "A compatible point estimate has the " + direction + " sign.",
                        "BIOLOGICAL_CHANGE": "A session difference persists under comparable acquisition and quality conditions.",
                        "ACQUISITION_CHANGE": "Recorded acquisition settings differ and estimates are sensitive to those settings.",
                        "QUALITY_EFFECT": "The relationship changes under justified quality-controlled analysis.",
                        "ALTERNATIVE_INPUT": "The relationship changes after accounting for measured common inputs.",
                    }[kind]
                    falsification = {
                        "DIRECTIONAL_ESTIMATE": content.falsification_conditions[0],
                        "BIOLOGICAL_CHANGE": "No difference under a sufficiently precise comparable measurement.",
                        "ACQUISITION_CHANGE": "No relevant acquisition change or sensitivity under comparable measurements.",
                        "QUALITY_EFFECT": "The estimate remains stable under adequate quality controls.",
                        "ALTERNATIVE_INPUT": "The relationship persists after adequate common-input adjustment.",
                    }[kind]
                    status_actual = [value] if kind == "DIRECTIONAL_ESTIMATE" else []
                    if kind == "ACQUISITION_CHANGE" and s.get("acquisition"):
                        status_actual = [{"acquisition": s["acquisition"]}]
                        if s["acquisition"] != group[0].get("acquisition"):
                            status = "PARTIALLY_SUPPORTED"
                    if kind == "QUALITY_EFFECT":
                        status_actual = [{"quality": s["quality"]}]
                        if s["quality"].get("warnings") or s["quality"].get("missing_regions"):
                            status = "PARTIALLY_SUPPORTED"
                    pred = Prediction(
                        prediction_id=stable("prediction", version, s["observation_id"]),
                        hypothesis_id=rootid,
                        hypothesis_version_id=version,
                        variable=" / ".join(pair),
                        direction=direction,
                        observation_ids=[s["observation_id"]],
                        modality=s["modality"],
                        expected_observation=expected,
                        falsification_condition=falsification,
                        assumption=content.assumptions[0],
                        status=status,
                        evidence_ids=[s["evidence_id"]],
                        actual=status_actual,
                    )
                    record(db, sid, "prediction", pred.model_dump(), version, s["evidence_id"])
                    assessment = assess(h, s, pred, policy=policy)
                    directional_assessments.append(assessment.relationship)
                    record(db, sid, "assessment", assessment.model_dump(), version, s["evidence_id"])
                    rel = (
                        R.SUPPORTS
                        if assessment.relationship == "SUPPORTS"
                        else R.CONTRADICTS
                        if assessment.relationship == "CONTRADICTS"
                        else R.QUALIFIES
                    )
                    if assessment.relationship != "INDETERMINATE":
                        g.edge(db, s["evidence_id"], version, rel, assessment.explanation, "FUTURE_AGENT")
                record(
                    db,
                    sid,
                    "uncertainty",
                    {
                        "hypothesis_id": rootid,
                        "version": version,
                        "evidence": [s["evidence_id"] for s in group],
                        "measurement": [s["quality"] for s in group],
                        "statistical": [
                            {"method": s["method"], "estimate": v} for s, v in zip(group, values)
                        ],
                        "model": "No model sensitivity or calibration established",
                        "independence": "Shared participant and source ancestry limit replication",
                        "scope": "Selected participant and sessions only",
                        "causal": "Unmeasured confounding remains possible",
                        "posterior": None,
                        "calibration": "Unavailable",
                    },
                    version,
                )
                outcomes = []
                controls = []
                scoped_ids = {s["observation_id"] for s in group}
                for row in db.execute("SELECT id FROM eg_nodes WHERE type='EXPERIMENTAL_OUTCOME'"):
                    outcome = g.node(db, row[0])
                    recorded_refs = outcome["metadata"].get("observation_ids") or {}
                    refs = (
                        set(recorded_refs.values()) if isinstance(recorded_refs, dict) else set(recorded_refs)
                    )
                    if refs and refs <= scoped_ids and outcome["status"] not in BAD:
                        outcomes.append(
                            {
                                "node_id": row[0],
                                "status": outcome["metadata"].get("status"),
                                "matched_random_streams": outcome["metadata"].get("matched_random_streams"),
                            }
                        )
                        for edge in db.execute(
                            "SELECT dst FROM eg_edges WHERE src=? AND rel='RESPONDED_TO' "
                            "AND id NOT IN (SELECT id FROM eg_retired)",
                            (row[0],),
                        ):
                            control = g.node(db, edge[0])
                            if control["node_type"] == N.NEGATIVE_CONTROL and control["status"] not in BAD:
                                controls.append(
                                    {
                                        "node_id": edge[0],
                                        "outcome_id": row[0],
                                        "execution_status": control["metadata"].get("execution_status"),
                                    }
                                )
                record(
                    db,
                    sid,
                    "causal",
                    {
                        "hypothesis_id": rootid,
                        "version": version,
                        "classification": "INTERVENTION_ASSOCIATION"
                        if outcomes
                        else "OBSERVATIONAL_ASSOCIATION_ONLY",
                        "nodes": [{"id": n, "role": "observed signal"} for n in pair]
                        + [{"id": "common_input", "role": "unobserved confounder"}],
                        "edges": [
                            {"source": "common_input", "target": n, "semantics": "hypothesized influence"}
                            for n in pair
                        ],
                        "assumptions": [
                            "No unmeasured common causes would be required for causal interpretation"
                        ],
                        "intervention_evidence": outcomes,
                        "negative_controls": controls,
                        "assignment": "Not established from available records",
                        "status": "CAUSAL_INTERPRETATION_UNSUPPORTED",
                    },
                    version,
                )
                # A sign reversal is a real contradiction of the descriptive stable-sign proposition.
                if (
                    kind == "DIRECTIONAL_ESTIMATE"
                    and directional_assessments[0] == "SUPPORTS"
                    and "CONTRADICTS" in directional_assessments[1:]
                ):
                    triggers = [
                        s["evidence_id"]
                        for s, relationship in zip(group, directional_assessments)
                        if relationship == "CONTRADICTS"
                    ]
                    narrowed = content.model_copy(
                        update={
                            "text": "In the first scoped recording, the estimated relationship has a "
                            + direction
                            + " sign.",
                            "temporal_scope": group[0]["session_id"],
                        }
                    )
                    new = add_version(
                        g,
                        db,
                        rootid,
                        N.HYPOTHESIS_VERSION,
                        narrowed,
                        2,
                        "Later computed estimate has the opposite sign; narrow to the first recording.",
                        version,
                        triggers,
                    )
                    g.state(db, new, "UNDER_REVIEW", "Narrowed after contradiction", "FUTURE_AGENT")
                    record(
                        db,
                        sid,
                        "revision",
                        {
                            "hypothesis_id": rootid,
                            "previous_version": version,
                            "new_version": new,
                            "operation": "NARROW_SCOPE",
                            "reason": "Opposite signed estimates in the selected sessions; no significance of change established.",
                            "trigger_evidence": triggers,
                        },
                        new,
                    )
                    record(
                        db,
                        sid,
                        "hypothesis",
                        {
                            **h,
                            "version": new,
                            "statement": narrowed.text,
                            "scope": [group[0]["observation_id"]],
                        },
                        new,
                    )
                    pred = Prediction(
                        prediction_id=stable("prediction", new, group[0]["observation_id"]),
                        hypothesis_id=rootid,
                        hypothesis_version_id=new,
                        variable=" / ".join(pair),
                        direction=direction,
                        observation_ids=[group[0]["observation_id"]],
                        modality=group[0]["modality"],
                        expected_observation="The first recording has the " + direction + " sign.",
                        falsification_condition=content.falsification_conditions[0],
                        assumption=content.assumptions[0],
                        status="CONFIRMED",
                        evidence_ids=[group[0]["evidence_id"]],
                        actual=[values[0]],
                    )
                    record(db, sid, "prediction", pred.model_dump(), new, group[0]["evidence_id"])
                    assessment = assess({**h, "version": new}, group[0], pred, policy=policy)
                    record(db, sid, "assessment", assessment.model_dump(), new, group[0]["evidence_id"])
                    g.edge(
                        db, group[0]["evidence_id"], new, R.SUPPORTS, assessment.explanation, "FUTURE_AGENT"
                    )
            for a, b in combinations(group, 2):
                record(
                    db,
                    sid,
                    "dependence",
                    {"left": a["evidence_id"], "right": b["evidence_id"], **dependence(a, b)},
                )
        record(db, sid, "comparison", comparison_payload(read_set(db, sid)["records"]))
        record(
            db,
            sid,
            "abstention",
            {
                "reason": "HYPOTHESES_NOT_DISCRIMINABLE" if sources and pair else "INSUFFICIENT_OBSERVATIONS",
                "conclusion": "Attribution of the measured relationship or change",
                "available_evidence": [s["evidence_id"] for s in sources],
                "unmet_requirements": [
                    "Discriminating controls, adequate repeated measurements and confounder assessment"
                ],
                "future_information": ["Comparable acquisitions and independently replicated measurements"],
                "policy_version": POLICY,
            },
        )
        g.audit(
            db,
            "REASONING_COMPLETED",
            sid,
            "Evidence-grounded reasoning persisted",
            "SYSTEM",
            context={"investigation_id": rid},
        )
        return read_set(db, sid)


def get_sets(root=None, investigation=None):
    g = Graph(root)
    with g.transaction() as db:
        initialize(db)
        rows = db.execute(
            "SELECT id FROM reasoning_sets WHERE (? IS NULL OR investigation=?) ORDER BY created DESC",
            (investigation, investigation),
        ).fetchall()
        return [read_set(db, r[0]) for r in rows]


def get_set(sid, root=None):
    g = Graph(root)
    with g.transaction() as db:
        initialize(db)
        return read_set(db, sid)


def reassess(root_id, root=None):
    g = Graph(root)
    with g.transaction() as db:
        initialize(db)
        version = current(db, g, root_id)
        sets = [
            r[0]
            for r in db.execute(
                "SELECT DISTINCT set_id FROM reasoning_records WHERE hypothesis_version=?",
                (version["node_id"],),
            )
        ]
        obsolete = []
        for row in db.execute(
            "SELECT evidence_id FROM reasoning_records WHERE hypothesis_version=? AND evidence_id IS NOT NULL",
            (version["node_id"],),
        ):
            if g.node(db, row[0])["status"] in BAD:
                obsolete.append(row[0])
        for nid in reachable(db, version["node_id"], ("DEPENDS_ON",)):
            node = g.node(db, nid)
            if node["node_type"] == N.EVIDENCE and node["status"] in BAD:
                obsolete.append(nid)
        if obsolete:
            g.state(db, version["node_id"], "REQUIRES_REASSESSMENT", "Evidence is obsolete", "SYSTEM")
        result = {
            "hypothesis_id": root_id,
            "version": version["node_id"],
            "obsolete_evidence": sorted(set(obsolete)),
            "status": "REQUIRES_REASSESSMENT" if obsolete else version["status"],
            "set_ids": sets,
        }
        for sid in sets:
            record(
                db,
                sid,
                "reassessment",
                {**result, "reason": "Current evidence and version status checked."},
                version["node_id"],
            )
        g.audit(db, "REASSESSMENT", root_id, "Current evidence checked", "SYSTEM", context=result)
        return result


def causal_assessment(set_id, hypothesis_id, root=None):
    g = Graph(root)
    with g.transaction() as db:
        initialize(db)
        data = read_set(db, set_id)
        rows = [r for r in data["records"] if r["kind"] == "causal" and r["hypothesis_id"] == hypothesis_id]
        if not rows:
            raise GraphError("No causal assessment for this scoped hypothesis")
        return rows[-1]


def abstain(set_id, root=None):
    g = Graph(root)
    with g.transaction() as db:
        initialize(db)
        data = read_set(db, set_id)
        return next(r for r in data["records"] if r["kind"] == "abstention")


def propose_revision(root_id, req: RevisionRequest, root=None):
    g = Graph(root)
    with g.transaction() as db:
        initialize(db)
        old = current(db, g, root_id)
        if old["node_id"] != req.expected_version:
            raise Conflict("Hypothesis version changed")
        row = db.execute(
            "SELECT set_id FROM reasoning_records WHERE hypothesis_version=? AND kind='hypothesis' LIMIT 1",
            (old["node_id"],),
        ).fetchone()
        if not row:
            raise GraphError("Hypothesis is not managed by this reasoning service")
        sid = row[0]
        header = read_set(db, sid)
        allowed = {s["observation_id"] for s in header["scope"]}
        if not set(req.observation_ids) <= allowed:
            raise GraphError("Revision observations must belong to the investigation")
        meta = old["metadata"]
        if meta.get("actor") == "HUMAN":
            raise Conflict("Human-authored hypotheses require human review")
        if req.operation not in ("NARROW_SCOPE", "MARK_INCONCLUSIVE", "RETAIN_HYPOTHESIS"):
            raise GraphError("This operation requires a reviewed scientific revision")
        if req.operation == "RETAIN_HYPOTHESIS":
            return record(
                db,
                sid,
                "reassessment",
                {
                    "hypothesis_id": root_id,
                    "version": old["node_id"],
                    "operation": req.operation,
                    "reason": req.reason,
                    "status": "RETAINED",
                },
                old["node_id"],
            )
        if req.operation == "NARROW_SCOPE" and not req.observation_ids:
            raise GraphError("Narrowing requires an explicit nonempty observation scope")
        if req.operation == "MARK_INCONCLUSIVE":
            g.state(db, old["node_id"], "INCONCLUSIVE", req.reason, "FUTURE_AGENT")
            return record(
                db,
                sid,
                "reassessment",
                {
                    "hypothesis_id": root_id,
                    "version": old["node_id"],
                    "operation": req.operation,
                    "reason": req.reason,
                    "status": "INCONCLUSIVE",
                },
                old["node_id"],
            )
        h = next(r for r in header["records"] if r["kind"] == "hypothesis" and r["version"] == old["node_id"])
        if not set(req.observation_ids) < set(h["scope"]):
            raise GraphError("New scope must be a proper subset of the current scope")
        content = KnowledgeInput.model_validate(
            {k: v for k, v in meta.items() if k in KnowledgeInput.model_fields}
        )
        content = content.model_copy(
            update={
                "temporal_scope": ", ".join(req.observation_ids),
                "actor": "FUTURE_AGENT",
                "text": content.text + " Scope restricted to the selected observations.",
            }
        )
        version = add_version(
            g,
            db,
            root_id,
            N.HYPOTHESIS_VERSION,
            content,
            int(old["version"]) + 1,
            req.reason,
            old["node_id"],
            [],
        )
        g.state(db, version, "UNDER_REVIEW", req.reason, "FUTURE_AGENT")
        record(
            db,
            sid,
            "hypothesis",
            {**h, "version": version, "scope": req.observation_ids, "statement": content.text},
            version,
        )
        return record(
            db,
            sid,
            "revision",
            {
                "hypothesis_id": root_id,
                "previous_version": old["node_id"],
                "new_version": version,
                "operation": req.operation,
                "reason": req.reason,
            },
            version,
        )


def comparison_payload(records, selected=None):
    hypotheses = {}
    for r in records:
        if r["kind"] == "hypothesis" and (selected is None or r["id"] in selected):
            hypotheses[r["id"]] = r
    summaries = []
    for hid, h in hypotheses.items():
        assessments = [
            r for r in records if r["kind"] == "assessment" and r["hypothesis_version_id"] == h["version"]
        ]
        groups = []
        for a in assessments:
            ancestry = a["dependence"].get("ancestry", {})
            key = set(ancestry.get("observations", [])) | set(ancestry.get("files", []))
            if not key:
                key = {a["evidence_id"]}
            overlap = [group for group in groups if key & group["ancestry"]]
            members = [a["evidence_id"]]
            for group in overlap:
                key.update(group["ancestry"])
                members.extend(group["evidence"])
                groups.remove(group)
            groups.append({"ancestry": key, "evidence": members})
        summaries.append(
            {
                "hypothesis_id": hid,
                "version": h["version"],
                "scope": h["scope"],
                "support": [
                    a["evidence_id"]
                    for a in assessments
                    if a["relationship"] in ("SUPPORTS", "STRONGLY_SUPPORTS", "WEAKLY_SUPPORTS")
                ],
                "contradiction": [
                    a["evidence_id"]
                    for a in assessments
                    if a["relationship"] in ("CONTRADICTS", "STRONGLY_CONTRADICTS", "WEAKLY_CONTRADICTS")
                ],
                "qualifies": [a["evidence_id"] for a in assessments if a["relationship"] == "QUALIFIES"],
                "indeterminate": [
                    a["evidence_id"] for a in assessments if a["relationship"] == "INDETERMINATE"
                ],
                "source_groups": [
                    {"ancestry": sorted(g["ancestry"]), "evidence": g["evidence"]} for g in groups
                ],
                "historical_versions": [
                    r["version"]
                    for r in records
                    if r["kind"] == "hypothesis" and r["id"] == hid and r["version"] != h["version"]
                ],
            }
        )
    pairs = {tuple(h["pair"]) for h in hypotheses.values()}
    if not summaries or not any(s["support"] or s["qualifies"] or s["contradiction"] for s in summaries):
        outcome = "INSUFFICIENT_EVIDENCE"
    elif len(pairs) > 1 or not set.intersection(*(set(h["scope"]) for h in hypotheses.values())):
        outcome = "HYPOTHESES_NOT_COMPARABLE"
    elif any(s["support"] and s["contradiction"] for s in summaries):
        outcome = "CONFLICTING_EVIDENCE"
    else:
        outcome = "MULTIPLE_HYPOTHESES_REMAIN_PLAUSIBLE"
    return {
        "outcome": outcome,
        "hypotheses": summaries,
        "posterior": None,
        "reason": "Comparisons preserve scope, contrary results and shared sources. Observational evidence does not establish causal attribution.",
        "missing_discriminators": [
            "Matched acquisition and quality controls",
            "Independent replication and confounder assessment",
        ],
    }


def compare(set_id, hypothesis_ids=None, root=None):
    g = Graph(root)
    with g.transaction() as db:
        initialize(db)
        data = read_set(db, set_id)
        hs = {r["id"]: r for r in data["records"] if r["kind"] == "hypothesis"}
        selected = set(hypothesis_ids or hs)
        if not selected <= set(hs):
            raise GraphError("Hypotheses must belong to this set")
        assessments = [
            r for r in data["records"] if r["kind"] == "assessment" and r["hypothesis_id"] in selected
        ]
        stale = [r["evidence_id"] for r in assessments if g.node(db, r["evidence_id"])["status"] in BAD]
        payload = comparison_payload(data["records"], selected)
        if stale:
            payload.update(outcome="INSUFFICIENT_EVIDENCE", reason="Obsolete evidence requires reassessment.")
        return record(
            db,
            set_id,
            "comparison",
            {**payload, "hypothesis_ids": sorted(selected), "stale_evidence": sorted(set(stale))},
        )


def evaluate(set_id, hypothesis_id, evidence_id, root=None):
    g = Graph(root)
    with g.transaction() as db:
        initialize(db)
        data = read_set(db, set_id)
        rows = [
            r
            for r in data["records"]
            if r["kind"] == "assessment"
            and r["hypothesis_id"] == hypothesis_id
            and r["evidence_id"] == evidence_id
        ]
        if not rows:
            raise GraphError("No scoped assessment for this hypothesis and evidence")
        if g.node(db, evidence_id)["status"] in BAD:
            raise Conflict("Evidence is obsolete; reassessment is required")
        return rows[-1]


def bayesian_estimate(req: BayesianRequest, root=None):
    """Conditional normal approximation for one measured parameter, never a hypothesis probability."""
    g = Graph(root)
    with g.transaction() as db:
        initialize(db)
        data = read_set(db, req.set_id)
        hs = [r for r in data["records"] if r["kind"] == "hypothesis" and r["id"] == req.hypothesis_id]
        if not hs or hs[-1]["hypothesis_type"] != "DIRECTIONAL_ESTIMATE":
            raise GraphError("A scoped directional estimate is required")
        h = hs[-1]
        rows = [
            r
            for r in data["records"]
            if r["kind"] == "assessment"
            and r["hypothesis_version_id"] == h["version"]
            and r["evidence_id"] == req.evidence_id
        ]
        if (
            not rows
            or g.node(db, req.evidence_id)["status"] in BAD
            or g.node(db, h["version"])["status"] in BAD
        ):
            raise Conflict("Current scoped evidence and hypothesis are required")
        a = rows[-1]
        actual = a["statistical_support"]["actual"]
        if a["relationship"] not in ("SUPPORTS", "CONTRADICTS") or len(actual) != 1:
            raise GraphError("A usable single estimate is required")
        value, se = actual[0].get("value"), actual[0].get("se")
        if value is None or se is None or not math.isfinite(se) or se <= 0 or abs(value) + 1.96 * se >= 1:
            raise GraphError("A finite bootstrap standard error away from the parameter boundary is required")

        def update(sd):
            variance = 1 / (1 / sd**2 + 1 / se**2)
            mean = variance * (req.prior_mean / sd**2 + value / se**2)
            return {
                "mean": mean,
                "sd": math.sqrt(variance),
                "probability_parameter_positive": NormalDist().cdf(mean / math.sqrt(variance)),
            }

        result = {
            "hypothesis_id": req.hypothesis_id,
            "hypothesis_version_id": h["version"],
            "evidence_id": req.evidence_id,
            "likelihood_model": req.likelihood_model,
            "prior": {"mean": req.prior_mean, "sd": req.prior_sd},
            "likelihood": {"estimate": value, "standard_error": se},
            "posterior": update(req.prior_sd),
            "sensitivity": {
                "prior_sd": req.sensitivity_prior_sd,
                "posterior": update(req.sensitivity_prior_sd),
            },
            "assumptions": [
                "Unbiased approximately normal estimate with fixed bootstrap standard error",
                "One source only; no independent replication assumed",
                "Normal prior and likelihood are approximations; exploratory pair selection is unadjusted",
            ],
            "calibration": "Unavailable",
            "interpretation": "Conditional probability of a positive parameter, not hypothesis truth.",
        }
        return record(db, req.set_id, "bayesian_estimate", result, h["version"], req.evidence_id)
