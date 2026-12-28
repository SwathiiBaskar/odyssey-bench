"""Persistent records separated from investigator storage."""

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from ..models import resolved_data_dir

LOCK = threading.RLock()


def stamp():
    return datetime.now(timezone.utc).isoformat()


def clean(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


class EvaluationStore:
    def __init__(self, root=None):
        self.root = Path(root) if root else resolved_data_dir()
        self.root.mkdir(parents=True, exist_ok=True)
        self.private = self.root / "evaluation_truth"
        self.private.mkdir(exist_ok=True)
        self.db = self.root / "evaluation.sqlite3"
        with self.connect() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS records (id TEXT PRIMARY KEY,kind TEXT NOT NULL,parent_id TEXT,created_at TEXT NOT NULL,document TEXT NOT NULL)"
            )
            db.execute("CREATE INDEX IF NOT EXISTS records_kind_parent ON records(kind,parent_id,created_at)")
            db.execute("CREATE INDEX IF NOT EXISTS records_parent ON records(parent_id,created_at)")
            db.execute("PRAGMA user_version=1")

    def connect(self):
        db = sqlite3.connect(self.db, timeout=30)
        db.row_factory = sqlite3.Row
        return db

    def put(self, kind, ident, doc, parent_id=None, immutable=False):
        body = {**doc, "record_id": ident}
        with LOCK, self.connect() as db:
            row = db.execute("SELECT document FROM records WHERE id=?", (ident,)).fetchone()
            if row and immutable:
                old = json.loads(row["document"])
                if clean(old) != clean(body):
                    raise ValueError("Immutable record cannot be changed")
                return old
            db.execute(
                "INSERT OR REPLACE INTO records VALUES (?,?,?,?,?)",
                (ident, kind, parent_id, body.get("created_at", stamp()), clean(body)),
            )
        return body

    def update(self, ident, changes):
        with LOCK, self.connect() as db:
            row = db.execute("SELECT document FROM records WHERE id=?", (ident,)).fetchone()
            if not row:
                raise KeyError(ident)
            body = {**json.loads(row["document"]), **changes}
            db.execute("UPDATE records SET document=? WHERE id=?", (clean(body), ident))
        return body

    def get(self, ident, kind=None):
        with self.connect() as db:
            row = db.execute("SELECT kind,document FROM records WHERE id=?", (ident,)).fetchone()
        return json.loads(row["document"]) if row and (kind is None or row["kind"] == kind) else None

    def list(self, kind=None, parent_id=None):
        query = "SELECT document FROM records WHERE 1=1"
        args = []
        if kind:
            query += " AND kind=?"
            args.append(kind)
        if parent_id:
            query += " AND parent_id=?"
            args.append(parent_id)
        query += " ORDER BY created_at,id"
        with self.connect() as db:
            rows = db.execute(query, args).fetchall()
        return [json.loads(row["document"]) for row in rows]
