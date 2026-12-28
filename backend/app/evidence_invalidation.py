"""Transactional dependency impact and scientific reassessment."""

import json
from .evidence_schema import N, Relation as R
from .evidence_repository import reachable, stable, unique, GraphError, Conflict

TECH = ("DERIVED_FROM", "DEPENDS_ON", "GENERATED_BY", "USES_CONFIGURATION", "HAS_SOURCE")
SCI = ("SUPPORTS", "CONTRADICTS", "QUALIFIES")
KNOW = {N.CLAIM_VERSION, N.HYPOTHESIS_VERSION}
CORRECTABLE = {N.OBSERVATION_VERSION, N.ANALYSIS_RESULT, N.EVIDENCE, N.PROCESSING_OPERATION}


def impact(g, db, req):
    source = g.node(db, req.node_id)
    if source["node_type"] not in CORRECTABLE:
        raise GraphError("Select a correctable version or result")
    if source["status"] in ("SUPERSEDED", "INVALIDATED", "STALE"):
        raise Conflict("Source is already obsolete")
    paths = reachable(db, req.node_id, TECH, reverse=True)
    # Scientific interpretation propagates forward along explicit evidence links.
    todo = list(paths)
    while todo:
        cur = todo.pop(0)
        for row in db.execute(
            "SELECT id,src,dst,rel FROM eg_edges WHERE src=? AND rel IN "
            "('SUPPORTS','CONTRADICTS','QUALIFIES') AND id NOT IN (SELECT id FROM eg_retired) ORDER BY id",
            (cur,),
        ):
            dst = row["dst"]
            if dst not in paths:
                paths[dst] = paths[cur] + [
                    {"edge_id": row["id"], "relation": row["rel"], "from": cur, "to": dst}
                ]
                todo.append(dst)
        # Explicit knowledge dependencies include revision triggers.
        for row in db.execute(
            "SELECT id,src,rel FROM eg_edges WHERE dst=? AND rel='DEPENDS_ON' "
            "AND id NOT IN (SELECT id FROM eg_retired) ORDER BY id",
            (cur,),
        ):
            dst = row["src"]
            if dst not in paths and g.node(db, dst)["node_type"] in KNOW:
                paths[dst] = paths[cur] + [
                    {"edge_id": row["id"], "relation": row["rel"], "from": cur, "to": dst}
                ]
                todo.append(dst)
    affected = []
    for nid, path in sorted(paths.items()):
        if nid == req.node_id:
            continue
        n = g.node(db, nid)
        state = "REQUIRES_REASSESSMENT" if n["node_type"] in KNOW else "STALE"
        affected.append(
            {"node_id": nid, "type": n["node_type"], "previous": n["status"], "new": state, "path": path}
        )
    token = stable("preview", req.node_id, req.correction, req.reason, req.actor, source["status"], affected)
    return {
        "source": req.node_id,
        "source_status": source["status"],
        "affected": affected,
        "preview_token": token,
    }


def preview(g, req):
    with g.transaction() as db:
        return impact(g, db, req)


def execute(g, req):
    fingerprint = stable("correction", req.node_id, req.correction, req.reason, req.actor)
    with g.transaction() as db:
        existing = db.execute("SELECT doc FROM eg_operations WHERE fingerprint=?", (fingerprint,)).fetchone()
        if existing:
            return json.loads(existing[0])
        plan = impact(g, db, req)
        if plan["preview_token"] != req.preview_token:
            raise Conflict("Impact changed; request a new preview")
        op = unique("inv")
        src = g.node(db, req.node_id)
        replacement = None
        if src["node_type"] == N.OBSERVATION_VERSION:
            replacement = g.put_node(
                db,
                N.OBSERVATION_VERSION,
                {"kind": "observation_correction", "id": op},
                src["title"] + " · correction",
                src["origin"],
                {
                    **src["metadata"],
                    "correction": req.correction,
                    "reason": req.reason,
                    "previous_version": req.node_id,
                    "artifact_reference": src["canonical_reference"],
                    "correction_kind": "metadata_annotation",
                },
                op,
                "ACTIVE",
                req.actor,
            )
            for row in db.execute(
                "SELECT dst,rel FROM eg_edges WHERE src=? AND rel IN "
                "('DERIVED_FROM','HAS_SOURCE','OBSERVED_IN')",
                (req.node_id,),
            ).fetchall():
                g.edge(db, replacement, row["dst"], row["rel"], req.reason, req.actor)
            for rel in (R.REVISES, R.SUPERSEDES):
                g.edge(db, replacement, req.node_id, rel, req.reason, req.actor)
            g.state(db, req.node_id, "SUPERSEDED", req.reason, req.actor, op)
        else:
            g.state(db, req.node_id, "INVALIDATED", req.reason, req.actor, op)
        queue = []
        for item in plan["affected"]:
            nid = item["node_id"]
            if item["previous"] in ("SUPERSEDED", "INVALIDATED"):
                continue
            g.state(db, nid, item["new"], req.reason, req.actor, op)
            if replacement:
                rel = R.REQUIRES_REASSESSMENT if item["type"] in KNOW else R.INVALIDATES
                g.edge(db, replacement, nid, rel, req.reason, req.actor)
            if item["type"] in KNOW:
                qid = unique("review")
                q = {
                    "queue_id": qid,
                    "node_id": nid,
                    "operation_id": op,
                    "status": "PENDING",
                    "reason": req.reason,
                    "path": item["path"],
                }
                db.execute(
                    "INSERT INTO eg_queue VALUES (?,?,?,?,?)", (qid, nid, op, "PENDING", json.dumps(q))
                )
                queue.append(q)
        result = {
            "operation_id": op,
            "source": req.node_id,
            "replacement": replacement,
            "correction": req.correction,
            "reason": req.reason,
            "affected": plan["affected"],
            "queue": queue,
        }
        db.execute("INSERT INTO eg_operations VALUES (?,?,?)", (op, fingerprint, json.dumps(result)))
        g.audit(
            db,
            "INVALIDATION_EXECUTED",
            req.node_id,
            req.reason,
            req.actor,
            plan["source_status"],
            "SUPERSEDED" if replacement else "INVALIDATED",
            op,
            {"replacement": replacement},
        )
        return result


def resolve_queue(g, qid, req):
    with g.transaction() as db:
        row = db.execute("SELECT * FROM eg_queue WHERE id=?", (qid,)).fetchone()
        if not row:
            raise GraphError("Review item not found")
        if row["status"] != "PENDING":
            raise Conflict("Review already resolved")
        doc = json.loads(row["doc"])
        doc["status"] = "REVIEWED"
        doc["reason_review"] = req.reason
        db.execute("UPDATE eg_queue SET status='REVIEWED',doc=? WHERE id=?", (json.dumps(doc), qid))
        g.audit(
            db,
            "REASSESSMENT_REVIEWED",
            row["node"],
            req.reason,
            req.actor,
            "PENDING",
            "REVIEWED",
            row["operation_id"],
        )
        return doc
