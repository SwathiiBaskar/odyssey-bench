"""HTTP interface for the persistent scientific evidence domain."""

import json
from fastapi import APIRouter, HTTPException, Query
from .evidence_schema import (
    N,
    Relation as R,
    ONTOLOGY,
    KnowledgeInput,
    Revision,
    EvidenceInput,
    EdgeInput,
    Reason,
    StatusChange,
    Correction,
    ExecuteCorrection,
    CollectionInput,
)
from .evidence_repository import Graph, GraphError, Missing, Conflict, reachable
from .evidence_provenance import sync
from .evidence_knowledge import (
    create_knowledge,
    revise,
    current,
    change_status,
    register_evidence,
    evidence_links,
)
from .evidence_invalidation import impact, preview, execute, resolve_queue, TECH

router = APIRouter(prefix="/api")


def guard(fn):
    try:
        return fn()
    except Missing as e:
        raise HTTPException(404, str(e)) from e
    except Conflict as e:
        raise HTTPException(409, str(e)) from e
    except (GraphError, ValueError) as e:
        raise HTTPException(422, str(e)) from e


def lookup(g, db, key, typ=None):
    row = db.execute("SELECT id FROM eg_nodes WHERE id=?", (key,)).fetchone()
    if not row:
        row = db.execute(
            "SELECT id FROM eg_nodes WHERE json_extract(ref,'$.id')=? AND type=?", (key, typ or "")
        ).fetchone()
    if not row:
        raise Missing("Object not found")
    n = g.node(db, row[0])
    if typ and n["node_type"] != typ:
        raise GraphError("Unexpected node type")
    return n


@router.post("/evidence-graph/sync")
def synchronize():
    return guard(lambda: sync(Graph()))


@router.get("/evidence-graph/summary")
def summary():
    def run():
        g = Graph()
        sync(g)
        with g.transaction() as db:
            return {
                "nodes": dict(db.execute("SELECT type,count(*) FROM eg_nodes GROUP BY type").fetchall()),
                "edges": dict(
                    db.execute(
                        "SELECT rel,count(*) FROM eg_edges WHERE id NOT IN "
                        "(SELECT id FROM eg_retired) GROUP BY rel"
                    ).fetchall()
                ),
                "ontology": {
                    r: {"source_types": sorted(a), "target_types": sorted(b), "meaning": m}
                    for r, (a, b, m) in ONTOLOGY.items()
                },
            }

    return guard(run)


@router.get("/evidence-graph/nodes")
def nodes(
    type: N | None = None,
    search: str = "",
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    def run():
        g = Graph()
        with g.transaction() as db:
            rows = db.execute(
                "SELECT id FROM eg_nodes WHERE (? IS NULL OR type=?) AND "
                "(json_extract(doc,'$.title') LIKE ? OR id LIKE ?) ORDER BY id LIMIT ? OFFSET ?",
                (type, type, "%" + search + "%", "%" + search + "%", limit, offset),
            ).fetchall()
            return [g.node(db, r[0]) for r in rows]

    return guard(run)


@router.get("/evidence-graph/nodes/{nid}")
def node(nid: str):
    def run():
        g = Graph()
        with g.transaction() as db:
            return g.node(db, nid)

    return guard(run)


@router.get("/evidence-graph/edges")
def edges(node_id: str | None = None, relation: R | None = None, limit: int = Query(200, ge=1, le=1000)):
    def run():
        g = Graph()
        with g.transaction() as db:
            rows = db.execute(
                "SELECT doc FROM eg_edges WHERE (? IS NULL OR src=? OR dst=?) AND "
                "(? IS NULL OR rel=?) AND id NOT IN (SELECT id FROM eg_retired) ORDER BY id LIMIT ?",
                (node_id, node_id, node_id, relation, relation, limit),
            ).fetchall()
            return [json.loads(r[0]) for r in rows]

    return guard(run)


@router.get("/evidence-graph/edges/{eid}")
def edge_detail(eid: str):
    def run():
        with Graph().transaction() as db:
            row = db.execute("SELECT doc FROM eg_edges WHERE id=?", (eid,)).fetchone()
            if not row:
                raise Missing("Edge not found")
            retired = db.execute("SELECT doc FROM eg_retired WHERE id=?", (eid,)).fetchone()
            return {**json.loads(row[0]), "retirement": json.loads(retired[0]) if retired else None}

    return guard(run)


@router.post("/evidence-graph/edges")
def add_edge(req: EdgeInput):
    def run():
        if req.relation not in (R.SUPPORTS, R.CONTRADICTS, R.QUALIFIES, R.ABOUT, R.DEPENDS_ON):
            raise GraphError("Provenance edges are registered by the source services")
        g = Graph()
        with g.transaction() as db:
            a = g.node(db, req.source)
            if req.relation in (R.SUPPORTS, R.CONTRADICTS, R.QUALIFIES) and a["status"] in (
                "STALE",
                "INVALIDATED",
                "SUPERSEDED",
                "WITHDRAWN",
            ):
                raise Conflict("Obsolete evidence cannot be linked to a current version")
            if req.relation == R.DEPENDS_ON and a["node_type"] not in (N.CLAIM_VERSION, N.HYPOTHESIS_VERSION):
                raise GraphError("Manual dependencies require a knowledge version")
            return {"edge_id": g.edge(db, req.source, req.target, req.relation, req.reason, req.actor)}

    return guard(run)


@router.post("/evidence-graph/link-evidence")
def link(req: EdgeInput):
    def run():
        if req.relation not in (R.SUPPORTS, R.CONTRADICTS, R.QUALIFIES):
            raise GraphError("Expected a scientific evidence relationship")
        g = Graph()
        with g.transaction() as db:
            target = g.node(db, req.target)
            source = g.node(db, req.source)
            if source["status"] in ("STALE", "INVALIDATED", "SUPERSEDED", "WITHDRAWN"):
                raise Conflict("Obsolete evidence cannot be linked to a current version")
            dest = (
                current(db, g, req.target)["node_id"]
                if target["node_type"] in (N.HYPOTHESIS, N.CLAIM)
                else req.target
            )
            if g.node(db, dest)["status"] == "SUPERSEDED":
                raise Conflict("Target version is superseded")
            return {
                "edge_id": g.edge(db, req.source, dest, req.relation, req.reason, req.actor),
                "target": dest,
            }

    return guard(run)


@router.post("/evidence-graph/edges/{eid}/retire")
def retire(eid: str, req: Reason):
    def run():
        g = Graph()
        with g.transaction() as db:
            row = db.execute("SELECT rel,src FROM eg_edges WHERE id=?", (eid,)).fetchone()
            if not row:
                raise Missing("Edge not found")
            if row[0] not in ("SUPPORTS", "CONTRADICTS", "QUALIFIES", "ABOUT", "DEPENDS_ON"):
                raise GraphError("Source provenance cannot be retired manually")
            if row[0] == "DEPENDS_ON" and g.node(db, row["src"])["node_type"] not in (
                N.CLAIM_VERSION,
                N.HYPOTHESIS_VERSION,
            ):
                raise GraphError("Source provenance cannot be retired manually")
            if db.execute("SELECT 1 FROM eg_retired WHERE id=?", (eid,)).fetchone():
                raise Conflict("Already retired")
            d = {**req.model_dump(), "edge_id": eid}
            db.execute("INSERT INTO eg_retired VALUES (?,?)", (eid, json.dumps(d)))
            g.audit(db, "EDGE_RETIRED", eid, req.reason, req.actor, new=d)
            return d

    return guard(run)


def neighborhood_data(g, nid, depth):
    with g.transaction() as db:
        g.node(db, nid)
        seen = {nid}
        frontier = {nid}
        found = {}
        for _ in range(depth):
            nxt = set()
            for cur in sorted(frontier):
                for row in db.execute(
                    "SELECT id,src,dst,doc FROM eg_edges WHERE (src=? OR dst=?) AND "
                    "id NOT IN (SELECT id FROM eg_retired) ORDER BY id",
                    (cur, cur),
                ):
                    other = row["dst"] if row["src"] == cur else row["src"]
                    if len(seen) >= 200 and other not in seen:
                        continue
                    found[row["id"]] = json.loads(row["doc"])
                    if other not in seen:
                        nxt.add(other)
                        seen.add(other)
            frontier = nxt
        return {"nodes": [g.node(db, x) for x in sorted(seen)], "edges": list(found.values()), "limit": 200}


@router.get("/evidence-graph/neighborhood/{nid}")
@router.get("/evidence-graph/subgraph/{nid}")
def neighborhood(nid: str, depth: int = Query(1, ge=1, le=3)):
    return guard(lambda: neighborhood_data(Graph(), nid, depth))


def trace_data(g, nid, forward=False):
    with g.transaction() as db:
        g.node(db, nid)
        paths = {nid: []}
        todo = [nid]
        while todo:
            cur = todo.pop(0)
            technical = TECH if forward else TECH + ("OBSERVED_IN", "PART_OF", "REVISES", "SUPERSEDES")
            for row in db.execute(
                "SELECT id,src,dst,rel FROM eg_edges WHERE (src=? OR dst=?) AND "
                "id NOT IN (SELECT id FROM eg_retired) ORDER BY id",
                (cur, cur),
            ):
                scientific = row["rel"] in ("SUPPORTS", "CONTRADICTS", "QUALIFIES")
                if forward and row["dst"] == cur and row["rel"] in technical:
                    nxt = row["src"]
                elif forward and row["src"] == cur and scientific:
                    nxt = row["dst"]
                elif not forward and row["src"] == cur and row["rel"] in technical:
                    nxt = row["dst"]
                elif not forward and row["dst"] == cur and scientific:
                    nxt = row["src"]
                else:
                    continue
                if nxt not in paths:
                    paths[nxt] = paths[cur] + [
                        {"edge_id": row["id"], "relation": row["rel"], "from": cur, "to": nxt}
                    ]
                    todo.append(nxt)
        return {
            "root": nid,
            "direction": "forward" if forward else "backward",
            "nodes": [g.node(db, n) for n in paths],
            "paths": paths,
        }


@router.get("/evidence-graph/trace/{nid}")
def trace(nid: str, direction: str = "backward"):
    if direction not in ("backward", "forward"):
        raise HTTPException(422, "Invalid direction")
    return guard(lambda: trace_data(Graph(), nid, direction == "forward"))


@router.post("/evidence")
def create_evidence(req: EvidenceInput):
    return guard(lambda: register_evidence(Graph(), req))


@router.get("/evidence")
def evidence_list():
    return nodes(N.EVIDENCE, "", 500, 0)


@router.get("/evidence/{eid}")
def evidence_detail(eid: str):
    def run():
        g = Graph()
        with g.transaction() as db:
            return lookup(g, db, eid, N.EVIDENCE)

    return guard(run)


@router.get("/evidence/{eid}/lineage")
def evidence_lineage(eid: str):
    return guard(lambda: trace_data(Graph(), evidence_detail(eid)["node_id"]))


@router.get("/evidence/{eid}/dependents")
def evidence_dependents(eid: str):
    return guard(lambda: trace_data(Graph(), evidence_detail(eid)["node_id"], True))


def ancestry(g, db, nid):
    p = reachable(db, nid, TECH + ("OBSERVED_IN",))
    ns = [g.node(db, k) for k in p]
    return {
        "observations": sorted({n["node_id"] for n in ns if n["node_type"] == N.OBSERVATION}),
        "sessions": sorted({n["node_id"] for n in ns if n["node_type"] == N.SESSION}),
        "files": sorted(
            {
                n["metadata"].get("sha256")
                for n in ns
                if n["node_type"] == N.SOURCE_FILE and n["metadata"].get("sha256")
            }
        ),
        "runs": sorted({n["node_id"] for n in ns if n["node_type"] == N.ANALYSIS_RUN}),
    }


@router.get("/evidence/{eid}/independence")
def independence(eid: str, other: str | None = None):
    def run():
        g = Graph()
        a = evidence_detail(eid)["node_id"]
        with g.transaction() as db:
            left = ancestry(g, db, a)
        if not other:
            return {
                "evidence": a,
                "ancestry": left,
                "note": "Source overlap does not establish statistical independence.",
            }
        b = evidence_detail(other)["node_id"]
        with g.transaction() as db:
            right = ancestry(g, db, b)
        return {
            "left": left,
            "right": right,
            "shared": {k: sorted(set(left[k]) & set(right[k])) for k in left},
            "note": "Disjoint recorded ancestry does not establish statistical independence.",
        }

    return guard(run)


def knowledge_list(typ):
    def run():
        g = Graph()
        with g.transaction() as db:
            return [
                {"root": g.node(db, r[0]), "current": current(db, g, r[0])}
                for r in db.execute("SELECT id FROM eg_nodes WHERE type=? ORDER BY id", (typ,)).fetchall()
            ]

    return guard(run)


def knowledge_detail(key, typ, history=False, links=False):
    def run():
        g = Graph()
        with g.transaction() as db:
            root = lookup(g, db, key, typ)["node_id"]
            if links:
                return evidence_links(g, db, current(db, g, root)["node_id"])
            if history:
                ids = db.execute("SELECT src FROM eg_edges WHERE dst=? AND rel='PART_OF'", (root,)).fetchall()
                return sorted([g.node(db, r[0]) for r in ids], key=lambda x: int(x["version"]))
            return {"root": g.node(db, root), "current": current(db, g, root)}

    return guard(run)


@router.post("/hypotheses")
def new_hyp(req: KnowledgeInput):
    return guard(lambda: create_knowledge(Graph(), N.HYPOTHESIS, req))


@router.get("/hypotheses")
def list_hyp():
    return knowledge_list(N.HYPOTHESIS)


@router.get("/hypotheses/{key}")
def get_hyp(key: str):
    return knowledge_detail(key, N.HYPOTHESIS)


@router.get("/hypotheses/{key}/history")
def hyp_history(key: str):
    return knowledge_detail(key, N.HYPOTHESIS, history=True)


@router.get("/hypotheses/{key}/evidence")
def hyp_evidence(key: str):
    return knowledge_detail(key, N.HYPOTHESIS, links=True)


@router.post("/hypotheses/{key}/versions")
def hyp_version(key: str, req: Revision):
    return guard(lambda: revise(Graph(), knowledge_detail(key, N.HYPOTHESIS)["root"]["node_id"], req))


@router.post("/hypotheses/{key}/status")
def hyp_status(key: str, req: StatusChange):
    return guard(lambda: change_status(Graph(), knowledge_detail(key, N.HYPOTHESIS)["root"]["node_id"], req))


@router.post("/claims")
def new_claim(req: KnowledgeInput):
    return guard(lambda: create_knowledge(Graph(), N.CLAIM, req))


@router.get("/claims")
def list_claim():
    return knowledge_list(N.CLAIM)


@router.get("/claims/{key}")
def get_claim(key: str):
    return knowledge_detail(key, N.CLAIM)


@router.get("/claims/{key}/history")
def claim_history(key: str):
    return knowledge_detail(key, N.CLAIM, history=True)


@router.get("/claims/{key}/evidence")
def claim_evidence(key: str):
    return knowledge_detail(key, N.CLAIM, links=True)


@router.post("/claims/{key}/versions")
def claim_version(key: str, req: Revision):
    return guard(lambda: revise(Graph(), knowledge_detail(key, N.CLAIM)["root"]["node_id"], req))


@router.post("/claims/{key}/status")
def claim_status(key: str, req: StatusChange):
    return guard(lambda: change_status(Graph(), knowledge_detail(key, N.CLAIM)["root"]["node_id"], req))


@router.post("/evidence-graph/invalidation/preview")
def invalidation_preview(req: Correction):
    return guard(lambda: preview(Graph(), req))


@router.post("/evidence-graph/invalidation/execute")
def invalidation_execute(req: ExecuteCorrection):
    return guard(lambda: execute(Graph(), req))


@router.get("/evidence-graph/invalidation/{op}")
def invalidation_get(op: str):
    def run():
        with Graph().transaction() as db:
            row = db.execute("SELECT doc FROM eg_operations WHERE id=?", (op,)).fetchone()
            if not row:
                raise Missing("Operation not found")
            return json.loads(row[0])

    return guard(run)


@router.get("/evidence-graph/reassessment-queue")
def queue():
    with Graph().transaction() as db:
        return [json.loads(r[0]) for r in db.execute("SELECT doc FROM eg_queue ORDER BY rowid DESC")]


@router.post("/evidence-graph/reassessment-queue/{qid}/review")
def review(qid: str, req: Reason):
    return guard(lambda: resolve_queue(Graph(), qid, req))


def affected(nid, typ):
    def run():
        g = Graph()
        with g.transaction() as db:
            g.node(db, nid)
            from .evidence_schema import Correction

            p = impact(g, db, Correction(node_id=nid, reason="Preview", correction="Preview"))
            return [a for a in p["affected"] if a["type"] == typ]

    return guard(run)


@router.get("/evidence-graph/affected-claims/{nid}")
def affected_claims(nid: str):
    return affected(nid, N.CLAIM_VERSION)


@router.get("/evidence-graph/affected-hypotheses/{nid}")
def affected_hypotheses(nid: str):
    return affected(nid, N.HYPOTHESIS_VERSION)


@router.get("/evidence-graph/audit")
def audit(
    target: str | None = None,
    operation: str | None = None,
    actor: str | None = None,
    operation_id: str | None = None,
    since: str | None = None,
    until: str | None = None,
    limit: int = Query(100, ge=1, le=500),
):
    with Graph().transaction() as db:
        rows = db.execute(
            "SELECT doc FROM eg_audit WHERE (? IS NULL OR target=?) AND (? IS NULL OR op=?) "
            "AND (? IS NULL OR actor=?) AND (? IS NULL OR operation_id=?) AND (? IS NULL OR time>=?) "
            "AND (? IS NULL OR time<=?) ORDER BY time DESC,id DESC LIMIT ?",
            (
                target,
                target,
                operation,
                operation,
                actor,
                actor,
                operation_id,
                operation_id,
                since,
                since,
                until,
                until,
                limit,
            ),
        )
        return [json.loads(r[0]) for r in rows]


@router.get("/evidence-graph/audit/{aid}")
def audit_detail(aid: str):
    def run():
        with Graph().transaction() as db:
            row = db.execute("SELECT doc FROM eg_audit WHERE id=?", (aid,)).fetchone()
            if not row:
                raise Missing("Audit entry not found")
            return json.loads(row[0])

    return guard(run)


@router.post("/evidence-graph/demo")
def demo():
    from .evidence_demo import run_demo

    return guard(run_demo)


@router.get("/evidence-graph/resolve/{nid}")
def resolve(nid: str, verify: bool = False):
    """Resolve recorded references without opening simulator truth or returning raw signals."""

    def run():
        from pathlib import Path
        from .registry import list_datasets
        from .fetch_demo import digest

        g = Graph()
        with g.transaction() as db:
            n = g.node(db, nid)
            reference = n["canonical_reference"]
            kind = reference["kind"]
            ident = reference["id"]
            tables = {
                "observation": "sim_observations" if ident.startswith("sim-") else "observations",
                "observation_configuration": "sim_observations"
                if ident.startswith("sim-")
                else "observations",
                "observation_quality": "sim_observations" if ident.startswith("sim-") else "observations",
                "observation_version": "sim_observations" if ident.startswith("sim-") else "observations",
                "analysis_run": "analysis_runs",
                "analysis_configuration": "analysis_runs",
                "analysis_artifact": "analysis_runs",
                "analysis_uncertainty": "analysis_runs",
                "synthetic_world": "long_worlds",
                "experimental_comparison": "long_comparisons",
            }
            exists = True
            file = None
            expected = None
            if kind in tables:
                try:
                    row = db.execute(
                        "SELECT document FROM " + tables[kind] + " WHERE id=?", (ident,)
                    ).fetchone()
                except Exception:
                    row = None
                exists = bool(row)
                if row:
                    doc = json.loads(row[0])
                    if kind == "analysis_artifact":
                        name = reference.get("artifact")
                        expected = doc.get("artifacts", {}).get(name)
                        exists = bool(expected) and name in (
                            "signals.npz",
                            "functional.npz",
                            "effective.npz",
                            "latent.npz",
                            "quality.npz",
                        )
                        if exists:
                            file = g.root / "analysis_runs" / ident / name
                    elif kind == "observation_version":
                        expected = (doc.get("provenance") or {}).get("file_checksums", {}).get("signal.npy")
                        file = (
                            g.root
                            / ("simulated_observations" if ident.startswith("sim-") else "observations")
                            / ident
                            / "signal.npy"
                        )
            elif kind == "source_file":
                path = reference.get("path")
                file = Path(path) if path else None
                expected = ident
                exists = bool(file and file.is_file())
            elif kind == "dataset":
                exists = any(d.dataset_id == ident for d in list_datasets())
                if not exists:
                    try:
                        exists = any(
                            json.loads(r[0])["dataset"]["dataset_id"] == ident
                            for r in db.execute("SELECT document FROM imports")
                        )
                    except Exception:
                        exists = False
            elif kind == "simulation_event":
                try:
                    row = db.execute(
                        "SELECT document FROM long_worlds WHERE id=?", (reference["world_id"],)
                    ).fetchone()
                    exists = bool(
                        row and any(e.get("event_id") == ident for e in json.loads(row[0]).get("events", []))
                    )
                    if not exists:
                        exists = any(
                            (json.loads(r[0]).get("control_event") or {}).get("event_id") == ident
                            for r in db.execute("SELECT document FROM long_comparisons")
                        )
                except Exception:
                    exists = False
            elif kind == "observation_correction":
                return {
                    "reference": reference,
                    "available": True,
                    "note": "Graph metadata annotation; original artifact unchanged",
                }
            elif kind in ("participant", "session", "cohort"):
                from .evidence_provenance import rows

                key = kind + "_id"
                observed = rows(db, "observations") + rows(db, "sim_observations")
                exists = any(o.get(key) == ident for o in observed)
                for record in rows(db, "imports") + rows(db, "worlds"):
                    cohort = record.get("cohort") or {}
                    people = record.get("participants", [])
                    if kind == "cohort":
                        exists = exists or cohort.get(key) == ident
                    elif kind == "participant":
                        exists = exists or any(p.get(key) == ident for p in people)
                    else:
                        exists = exists or any(
                            s.get(key) == ident for p in people for s in p.get("sessions", [])
                        )
            elif kind not in (
                "knowledge",
                "knowledge_version",
                "evidence",
                "evidence_collection",
                "participant",
                "session",
                "cohort",
            ):
                exists = False
            file_exists = file.is_file() if file else None
            if file is not None:
                exists = exists and file_exists
            actual = digest(file) if verify and file_exists and expected else None
            return {
                "reference": reference,
                "available": exists,
                "file_present": file_exists,
                "expected_sha256": expected,
                "verified": actual == expected if actual else None,
                "note": "Availability covers this reference only. Inspect lineage for missing upstream references.",
            }

    return guard(run)


@router.post("/evidence-collections")
def create_collection(req: CollectionInput):
    def run():
        from .evidence_repository import unique

        g = Graph()
        with g.transaction() as db:
            for eid in req.evidence_ids:
                if g.node(db, eid)["node_type"] != N.EVIDENCE:
                    raise GraphError("Collection members must be evidence")
            nid = g.put_node(
                db,
                N.EVIDENCE_COLLECTION,
                {"kind": "evidence_collection", "id": unique("collection")},
                req.label,
                "SCIENTIFIC_INTERPRETATION",
                {"description": req.description},
                actor=req.actor,
            )
            for eid in req.evidence_ids:
                g.edge(db, eid, nid, R.PART_OF, "Collection membership", req.actor)
            return g.node(db, nid)

    return guard(run)


@router.get("/evidence-collections")
def collections():
    return nodes(N.EVIDENCE_COLLECTION, "", 500, 0)


@router.get("/evidence/{eid}/history")
def evidence_history(eid: str):
    def run():
        g = Graph()
        with g.transaction() as db:
            root = lookup(g, db, eid, N.EVIDENCE)["node_id"]
            seen = {root}
            todo = [root]
            while todo:
                cur = todo.pop()
                for row in db.execute(
                    "SELECT src,dst FROM eg_edges WHERE (src=? OR dst=?) AND rel IN ('REVISES','SUPERSEDES')",
                    (cur, cur),
                ):
                    other = row["dst"] if row["src"] == cur else row["src"]
                    if other not in seen:
                        seen.add(other)
                        todo.append(other)
            return sorted((g.node(db, n) for n in seen), key=lambda n: int(n["version"] or 1))

    return guard(run)
