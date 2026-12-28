"""SQLite graph storage. All writes occur inside one immediate transaction."""

import hashlib
import json
import sqlite3
import uuid
from contextlib import contextmanager
from .models import resolved_data_dir
from .observations import now
from .evidence_schema import N, Relation, ONTOLOGY


def dump(v):
    return json.dumps(v, sort_keys=True, separators=(",", ":"), allow_nan=False)


def stable(prefix, *parts):
    return prefix + "-" + hashlib.sha256(dump(parts).encode()).hexdigest()[:24]


def unique(prefix):
    return prefix + "-" + uuid.uuid4().hex


class GraphError(ValueError):
    pass


class Missing(GraphError):
    pass


class Conflict(GraphError):
    pass


class Graph:
    def __init__(self, root=None):
        self.root = root or resolved_data_dir()
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / "metadata.sqlite3"
        with self.transaction() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS eg_migrations(version INTEGER PRIMARY KEY, applied TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS eg_nodes(id TEXT PRIMARY KEY,type TEXT NOT NULL,ref TEXT NOT NULL,
              doc TEXT NOT NULL, UNIQUE(type,ref));
            CREATE INDEX IF NOT EXISTS eg_node_type ON eg_nodes(type);
            CREATE TABLE IF NOT EXISTS eg_states(id TEXT PRIMARY KEY REFERENCES eg_nodes(id),
              status TEXT NOT NULL, updated TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS eg_edges(id TEXT PRIMARY KEY,src TEXT NOT NULL REFERENCES eg_nodes(id),
              dst TEXT NOT NULL REFERENCES eg_nodes(id),rel TEXT NOT NULL,doc TEXT NOT NULL,
              UNIQUE(src,dst,rel));
            CREATE INDEX IF NOT EXISTS eg_edge_dst ON eg_edges(dst,rel);
            CREATE INDEX IF NOT EXISTS eg_edge_src ON eg_edges(src,rel);
            CREATE TABLE IF NOT EXISTS eg_retired(id TEXT PRIMARY KEY REFERENCES eg_edges(id),doc TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS eg_audit(id TEXT PRIMARY KEY,time TEXT NOT NULL,op TEXT NOT NULL,
              actor TEXT NOT NULL,target TEXT NOT NULL,operation_id TEXT,doc TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS eg_audit_target ON eg_audit(target,time);
            CREATE INDEX IF NOT EXISTS eg_audit_time ON eg_audit(time);
            CREATE TABLE IF NOT EXISTS eg_operations(id TEXT PRIMARY KEY,fingerprint TEXT UNIQUE NOT NULL,doc TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS eg_queue(id TEXT PRIMARY KEY,node TEXT NOT NULL REFERENCES eg_nodes(id),
              operation_id TEXT NOT NULL,status TEXT NOT NULL,doc TEXT NOT NULL, UNIQUE(node,operation_id));
            """)
            db.execute("INSERT OR IGNORE INTO eg_migrations VALUES (1,?)", (now(),))

    @contextmanager
    def transaction(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def audit(
        self, db, op, target, reason, actor="SYSTEM", previous=None, new=None, operation_id=None, context=None
    ):
        doc = {
            "audit_id": unique("audit"),
            "timestamp": now(),
            "operation": op,
            "target": target,
            "actor_type": actor,
            "reason": reason,
            "previous": previous,
            "new": new,
            "operation_id": operation_id,
            "context": context or {},
        }
        db.execute(
            "INSERT INTO eg_audit VALUES (?,?,?,?,?,?,?)",
            (doc["audit_id"], doc["timestamp"], op, actor, target, operation_id, dump(doc)),
        )
        return doc

    def node(self, db, nid):
        row = db.execute(
            "SELECT n.doc,s.status,s.updated FROM eg_nodes n JOIN eg_states s ON n.id=s.id WHERE n.id=?",
            (nid,),
        ).fetchone()
        if not row:
            raise Missing("Node not found: " + nid)
        return {**json.loads(row["doc"]), "status": row["status"], "modified_at": row["updated"]}

    def put_node(
        self, db, typ, ref, label, origin, metadata=None, version=None, status="ACTIVE", actor="SYSTEM"
    ):
        typ = N(typ)
        if origin not in (
            "REAL_SOURCE",
            "DERIVED_ESTIMATE",
            "SYNTHETIC_OBSERVATION",
            "SCIENTIFIC_INTERPRETATION",
            "SYNTHETIC_CONFIGURATION",
        ):
            raise GraphError("Unsupported origin")
        nid = stable("eg", typ, ref)
        if db.execute("SELECT 1 FROM eg_nodes WHERE id=?", (nid,)).fetchone():
            return nid
        stamp = now()
        doc = {
            "node_id": nid,
            "node_type": typ,
            "canonical_reference": ref,
            "title": label,
            "origin": origin,
            "version": version,
            "created_at": stamp,
            "modified_at": stamp,
            "status": status,
            "metadata": metadata or {},
            "provenance_references": [ref],
        }
        db.execute("INSERT INTO eg_nodes VALUES (?,?,?,?)", (nid, typ, dump(ref), dump(doc)))
        db.execute("INSERT INTO eg_states VALUES (?,?,?)", (nid, status, stamp))
        self.audit(
            db,
            "NODE_VERSION_CREATED" if version else "NODE_CREATED",
            nid,
            "Register scientific object",
            actor,
            new=nid,
            context={"reference": ref},
        )
        return nid

    def edge(self, db, src, dst, rel, reason, actor="SYSTEM"):
        rel = Relation(rel)
        a, b = self.node(db, src), self.node(db, dst)
        allowed_a, allowed_b, _ = ONTOLOGY[rel]
        if a["node_type"] not in allowed_a or b["node_type"] not in allowed_b or src == dst:
            raise GraphError(f"Invalid {rel} direction for {a['node_type']} and {b['node_type']}")
        if rel in (Relation.REVISES, Relation.SUPERSEDES) and a["node_type"] != b["node_type"]:
            raise GraphError("Revision types must match")
        eid = stable("edge", src, dst, rel)
        row = db.execute("SELECT id FROM eg_edges WHERE id=?", (eid,)).fetchone()
        if row:
            if db.execute("SELECT 1 FROM eg_retired WHERE id=?", (eid,)).fetchone():
                raise Conflict("Relationship was retired; historical links cannot be rewritten")
            return eid
        if rel in (
            Relation.DERIVED_FROM,
            Relation.DEPENDS_ON,
            Relation.GENERATED_BY,
            Relation.USES_CONFIGURATION,
            Relation.REVISES,
            Relation.SUPERSEDES,
        ):
            # Prevent cycles across scientific dependency and version chains.
            kinds = (
                "DERIVED_FROM",
                "DEPENDS_ON",
                "GENERATED_BY",
                "USES_CONFIGURATION",
                "REVISES",
                "SUPERSEDES",
            )
            if src in reachable(db, dst, kinds, reverse=False):
                raise GraphError("Relationship would create a dependency cycle")
        doc = {
            "edge_id": eid,
            "source": src,
            "target": dst,
            "relation": rel,
            "reason": reason,
            "actor_type": actor,
            "created_at": now(),
        }
        db.execute("INSERT INTO eg_edges VALUES (?,?,?,?,?)", (eid, src, dst, rel, dump(doc)))
        self.audit(db, "EDGE_CREATED", eid, reason, actor, new=doc)
        return eid

    def state(self, db, nid, status, reason, actor, operation_id=None):
        old = self.node(db, nid)["status"]
        if old == status:
            return
        db.execute("UPDATE eg_states SET status=?,updated=? WHERE id=?", (status, now(), nid))
        self.audit(db, "STATUS_TRANSITION", nid, reason, actor, old, status, operation_id)


def reachable(db, start, relations, reverse=False):
    """Return deterministic shortest paths using only explicitly selected edge types."""
    paths = {start: []}
    todo = [start]
    placeholders = ",".join("?" for _ in relations)
    while todo:
        cur = todo.pop(0)
        col = "dst" if reverse else "src"
        rows = db.execute(
            f"SELECT id,src,dst,rel FROM eg_edges WHERE {col}=? AND rel IN ({placeholders}) "
            "AND id NOT IN (SELECT id FROM eg_retired) ORDER BY id",
            (cur, *relations),
        ).fetchall()
        for row in rows:
            nxt = row["src"] if reverse else row["dst"]
            if nxt not in paths:
                paths[nxt] = paths[cur] + [
                    {"edge_id": row["id"], "relation": row["rel"], "from": cur, "to": nxt}
                ]
                todo.append(nxt)
    return paths
