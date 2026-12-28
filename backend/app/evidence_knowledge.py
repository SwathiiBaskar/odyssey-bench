"""Manual knowledge registration and immutable version history."""

import json
from .evidence_schema import N, Relation as R, KnowledgeValidation
from .evidence_repository import GraphError, Missing, Conflict, unique, stable


def current(db, graph, root):
    graph.node(db, root)
    rows = db.execute(
        "SELECT src FROM eg_edges WHERE dst=? AND rel='PART_OF' ORDER BY rowid", (root,)
    ).fetchall()
    versions = [graph.node(db, r[0]) for r in rows]
    if not versions:
        raise Missing("No versions for " + root)
    return max(versions, key=lambda n: int(n["version"]))


def validate_scope(db, g, c):
    for typ, ids in ((N.PARTICIPANT, c.participant_ids), (N.COHORT, [c.cohort_id] if c.cohort_id else [])):
        for identifier in ids:
            if not db.execute(
                "SELECT 1 FROM eg_nodes WHERE type=? AND ref LIKE ?",
                (typ, '%"id":' + json.dumps(identifier) + "%"),
            ).fetchone():
                raise GraphError("Unknown scope identifier: " + identifier)
    from .atlas import regions

    valid = {r.region_id for r in regions()}
    if any(r not in valid for r in c.regions):
        raise GraphError("Unknown atlas region")


def create_knowledge(g, kind, content):
    KnowledgeValidation.check(content, kind)
    with g.transaction() as db:
        validate_scope(db, g, content)
        rootid = unique("hyp" if kind == N.HYPOTHESIS else "claim")
        root = g.put_node(
            db,
            kind,
            {"kind": "knowledge", "id": rootid},
            content.label,
            "SCIENTIFIC_INTERPRETATION",
            {"knowledge_id": rootid},
            actor=content.actor,
        )
        typ = N.HYPOTHESIS_VERSION if kind == N.HYPOTHESIS else N.CLAIM_VERSION
        vid = add_version(g, db, root, typ, content, 1, "Initial registration", None, [])
        return {"id": rootid, "node_id": root, "current": g.node(db, vid)}


def add_version(g, db, root, typ, content, number, reason, previous, triggers):
    for e in triggers:
        if g.node(db, e)["node_type"] != N.EVIDENCE:
            raise GraphError("Revision triggers must be evidence")
    meta = {
        **content.model_dump(),
        "revision_reason": reason,
        "previous_version": previous,
        "trigger_evidence": triggers,
    }
    vid = g.put_node(
        db,
        typ,
        {"kind": "knowledge_version", "id": unique("v")},
        content.label,
        "SCIENTIFIC_INTERPRETATION",
        meta,
        str(number),
        "DRAFT",
        content.actor,
    )
    g.edge(db, vid, root, R.PART_OF, reason, content.actor)
    if previous:
        for rel in (R.REVISES, R.SUPERSEDES):
            g.edge(db, vid, previous, rel, reason, content.actor)
        g.state(db, previous, "SUPERSEDED", reason, content.actor)
        g.audit(
            db,
            "HYPOTHESIS_REVISED" if typ == N.HYPOTHESIS_VERSION else "CLAIM_REVISED",
            root,
            reason,
            content.actor,
            previous,
            vid,
        )
    for e in triggers:
        g.edge(db, vid, e, R.DEPENDS_ON, reason, content.actor)
    for typ, identifiers in (
        (N.PARTICIPANT, content.participant_ids),
        (N.COHORT, [content.cohort_id] if content.cohort_id else []),
    ):
        for ident in identifiers:
            row = db.execute(
                "SELECT id FROM eg_nodes WHERE type=? AND json_extract(ref,'$.id')=?", (typ, ident)
            ).fetchone()
            if row:
                g.edge(db, vid, row[0], R.ABOUT, reason, content.actor)
    if content.analysis_run_id:
        row = db.execute(
            "SELECT id FROM eg_nodes WHERE type='ANALYSIS_RUN' AND json_extract(ref,'$.id')=?",
            (content.analysis_run_id,),
        ).fetchone()
        if not row:
            raise GraphError("Unknown analysis run")
        g.edge(db, vid, row[0], R.DEPENDS_ON, reason, content.actor)
    if content.uncertainty_reference:
        if g.node(db, content.uncertainty_reference)["node_type"] != N.UNCERTAINTY_REPORT:
            raise GraphError("Expected an uncertainty report node")
        g.edge(db, vid, content.uncertainty_reference, R.DEPENDS_ON, reason, content.actor)
    return vid


def revise(g, root, revision):
    with g.transaction() as db:
        old = current(db, g, root)
        if old["node_id"] != revision.expected_version:
            raise Conflict("Current version changed")
        kind = g.node(db, root)["node_type"]
        if kind not in (N.HYPOTHESIS, N.CLAIM):
            raise GraphError("Expected a knowledge root")
        KnowledgeValidation.check(revision.content, kind)
        validate_scope(db, g, revision.content)
        typ = N.HYPOTHESIS_VERSION if kind == N.HYPOTHESIS else N.CLAIM_VERSION
        vid = add_version(
            g,
            db,
            root,
            typ,
            revision.content,
            int(old["version"]) + 1,
            revision.reason,
            old["node_id"],
            revision.trigger_evidence,
        )
        return g.node(db, vid)


TRANSITIONS = {
    "DRAFT": {"OPEN", "ARCHIVED"},
    "OPEN": {"UNDER_REVIEW", "ARCHIVED"},
    "UNDER_REVIEW": {"SUPPORTED", "CONTRADICTED", "INCONCLUSIVE", "OPEN", "ARCHIVED"},
    "SUPPORTED": {"UNDER_REVIEW", "REQUIRES_REASSESSMENT", "ARCHIVED"},
    "CONTRADICTED": {"UNDER_REVIEW", "REQUIRES_REASSESSMENT", "ARCHIVED"},
    "INCONCLUSIVE": {"UNDER_REVIEW", "REQUIRES_REASSESSMENT", "ARCHIVED"},
    "REQUIRES_REASSESSMENT": {"UNDER_REVIEW", "ARCHIVED"},
}


def change_status(g, root, req):
    with g.transaction() as db:
        v = current(db, g, root)
        if v["node_id"] != req.expected_version:
            raise Conflict("Current version changed")
        if req.status not in TRANSITIONS.get(v["status"], set()):
            raise GraphError("Invalid status transition")
        if req.status in ("SUPPORTED", "CONTRADICTED"):
            rel = "SUPPORTS" if req.status == "SUPPORTED" else "CONTRADICTS"
            if not db.execute(
                "SELECT 1 FROM eg_edges e JOIN eg_states s ON s.id=e.src WHERE e.dst=? AND e.rel=? "
                "AND s.status NOT IN ('STALE','INVALIDATED','SUPERSEDED','WITHDRAWN') "
                "AND e.id NOT IN (SELECT id FROM eg_retired)",
                (v["node_id"], rel),
            ).fetchone():
                raise GraphError("A reviewed status requires a corresponding evidence relationship")
        g.state(db, v["node_id"], req.status, req.reason, req.actor)
        return g.node(db, v["node_id"])


def register_evidence(g, req):
    with g.transaction() as db:
        source = g.node(db, req.source_node_id)
        allowed = {
            "DIRECT": {N.OBSERVATION_VERSION},
            "DERIVED": {N.ANALYSIS_RESULT},
            "QUALITY": {N.QUALITY_ASSESSMENT},
            "EXPERIMENTAL": {N.EXPERIMENTAL_OUTCOME},
        }
        if source["node_type"] not in allowed[req.evidence_type]:
            raise GraphError("Evidence type does not match source")
        if source["status"] in ("STALE", "INVALIDATED", "SUPERSEDED", "WITHDRAWN"):
            raise GraphError("Cannot register current evidence from an obsolete source")
        if len(set([req.source_node_id, *req.additional_source_node_ids])) != 1 + len(
            req.additional_source_node_ids
        ):
            raise GraphError("Evidence source references must be distinct")
        additional = []
        for sid in req.additional_source_node_ids:
            item = g.node(db, sid)
            if item["node_type"] not in allowed[req.evidence_type] or item["status"] in (
                "STALE",
                "INVALIDATED",
                "SUPERSEDED",
                "WITHDRAWN",
            ):
                raise GraphError("Additional source has an incompatible type or status")
            additional.append(item)
        meta = source["metadata"]
        previous = None
        if req.supersedes:
            previous = g.node(db, req.supersedes)
            if previous["node_type"] != N.EVIDENCE or not req.reason:
                raise GraphError("Evidence revision requires a predecessor and reason")
            if previous["status"] == "SUPERSEDED":
                raise Conflict("Evidence already superseded")
        # Scope is inherited from the source, never promoted to a cohort.
        run = meta.get("analysis_run_id")
        if run:
            rn = stable("eg", N.ANALYSIS_RUN, {"kind": "analysis_run", "id": run})
            meta = {**g.node(db, rn)["metadata"], **meta}
        source_meta = [meta]
        for item in additional:
            m = item["metadata"]
            if m.get("analysis_run_id"):
                rn = stable("eg", N.ANALYSIS_RUN, {"kind": "analysis_run", "id": m["analysis_run_id"]})
                m = {**g.node(db, rn)["metadata"], **m}
            if any(m.get(k) != meta.get(k) for k in ("participant_id", "modality")):
                raise GraphError("Combined evidence must retain the same participant and modality")
            source_meta.append(m)
        scope = {
            k: meta.get(k) for k in ("participant_id", "session_id", "modality", "input_observation_ids")
        }
        scope["session_ids"] = sorted({m["session_id"] for m in source_meta if m.get("session_id")})
        scope["input_observation_ids"] = sorted(
            {oid for m in source_meta for oid in (m.get("input_observation_ids") or [])}
        )
        uncertainty = (
            stable("eg", N.UNCERTAINTY_REPORT, {"kind": "analysis_uncertainty", "id": run}) if run else None
        )
        doc = {
            **req.model_dump(),
            "scope": scope,
            "analysis_run_id": run,
            "analysis_run_ids": [m["analysis_run_id"] for m in source_meta if m.get("analysis_run_id")],
            "observation_id": source["canonical_reference"].get("id")
            if source["node_type"] == N.OBSERVATION_VERSION
            else None,
            "participant_id": meta.get("participant_id"),
            "session_id": meta.get("session_id"),
            "modality": meta.get("modality"),
            "method": (meta.get("functional") or {}).get("method")
            or (meta.get("configuration") or {}).get("functional"),
            "methods": [
                (m.get("functional") or {}).get("method") or (m.get("configuration") or {}).get("functional")
                for m in source_meta
            ],
            "source_reference": source["canonical_reference"],
            "source_checksum": meta.get("sha256") or meta.get("source_checksum") or meta.get("checksum"),
            "previous_version": req.supersedes,
            "quality_status": meta.get("status") or meta.get("processing_status") or source["status"],
            "uncertainty_reference": uncertainty,
            "uncertainty_references": [
                stable(
                    "eg", N.UNCERTAINTY_REPORT, {"kind": "analysis_uncertainty", "id": m["analysis_run_id"]}
                )
                for m in source_meta
                if m.get("analysis_run_id")
            ],
            "population_scope": req.population_scope or "Source scope",
            "origin_classification": source["origin"],
        }
        if req.population_scope and req.population_scope.upper() in ("COHORT", "POPULATION"):
            raise GraphError("This source is participant-level; cohort evidence requires an aggregate source")
        number = str(int(previous["version"] or 1) + 1) if previous else "1"
        refid = unique("ev")
        eid = g.put_node(
            db,
            N.EVIDENCE,
            {"kind": "evidence", "id": refid},
            req.description[:100],
            "SCIENTIFIC_INTERPRETATION",
            doc,
            number,
            req.validity,
            req.actor,
        )
        g.edge(db, eid, req.source_node_id, R.DERIVED_FROM, req.reason or "Evidence registration", req.actor)
        for sid in req.additional_source_node_ids:
            g.edge(db, eid, sid, R.DERIVED_FROM, req.reason or "Additional evidence source", req.actor)
        if previous:
            for rel in (R.REVISES, R.SUPERSEDES):
                g.edge(db, eid, req.supersedes, rel, req.reason, req.actor)
            g.state(db, req.supersedes, "SUPERSEDED", req.reason, req.actor)
        return g.node(db, eid)


def evidence_links(g, db, nid):
    g.node(db, nid)
    rows = db.execute(
        "SELECT doc FROM eg_edges WHERE (src=? OR dst=?) AND rel IN ('SUPPORTS','CONTRADICTS','QUALIFIES') "
        "AND id NOT IN (SELECT id FROM eg_retired) ORDER BY id",
        (nid, nid),
    ).fetchall()
    return [json.loads(r[0]) for r in rows]
