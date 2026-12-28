"""Durable run snapshots and scoped, append-only investigation records."""

import json
import sqlite3
import threading
import uuid
from pathlib import Path
from ..models import resolved_data_dir
from ..observations import now
from ..analysis_service import checksum


def uid(prefix):
    return prefix + "-" + uuid.uuid4().hex


class InvestigationStore:
    def __init__(self, root=None):
        self.root = Path(root) if root else resolved_data_dir()
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / "investigator.sqlite3"
        self.lock = threading.RLock()
        with self.connect() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, updated TEXT, body TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS records(id TEXT PRIMARY KEY, run_id TEXT NOT NULL,
              kind TEXT NOT NULL, scope TEXT, created TEXT NOT NULL, body TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS record_run ON records(run_id,kind,created);
            CREATE INDEX IF NOT EXISTS record_scope ON records(scope,kind);
            """)

    def connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        return db

    def save(self, run):
        with self.lock, self.connect() as db:
            run["updated_at"] = now()
            db.execute(
                "INSERT OR REPLACE INTO runs VALUES (?,?,?)",
                (run["investigation_id"], run["updated_at"], json.dumps(run, allow_nan=False)),
            )

    def get(self, rid):
        with self.connect() as db:
            row = db.execute("SELECT body FROM runs WHERE id=?", (rid,)).fetchone()
        return json.loads(row[0]) if row else None

    def list(self):
        with self.connect() as db:
            rows = db.execute("SELECT body FROM runs ORDER BY updated DESC").fetchall()
        return [json.loads(r[0]) for r in rows]

    def record(self, rid, kind, body, scope=None, key=None):
        item = {**body, "record_id": key or uid(kind), "investigation_id": rid, "timestamp": now()}
        with self.lock, self.connect() as db:
            db.execute(
                "INSERT OR IGNORE INTO records VALUES (?,?,?,?,?,?)",
                (item["record_id"], rid, kind, scope, item["timestamp"], json.dumps(item, allow_nan=False)),
            )
        return self.record_get(item["record_id"])

    def record_get(self, key):
        with self.connect() as db:
            row = db.execute("SELECT body FROM records WHERE id=?", (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def update_record(self, key, changes):
        with self.lock, self.connect() as db:
            row = db.execute("SELECT body FROM records WHERE id=?", (key,)).fetchone()
            if not row:
                raise KeyError(key)
            body = {**json.loads(row[0]), **changes}
            db.execute("UPDATE records SET body=? WHERE id=?", (json.dumps(body, allow_nan=False), key))
        return body

    def records(self, rid=None, kind=None, scope=None):
        conditions, args = [], []
        for column, value in (("run_id", rid), ("kind", kind), ("scope", scope)):
            if value is not None:
                conditions.append(column + "=?")
                args.append(value)
        sql = "SELECT body FROM records" + (" WHERE " + " AND ".join(conditions) if conditions else "")
        with self.connect() as db:
            rows = db.execute(sql + " ORDER BY created, rowid", args).fetchall()
        return [json.loads(r[0]) for r in rows]

    def checkpoint(self, run):
        snapshot = json.loads(json.dumps(run))
        return self.record(
            run["investigation_id"],
            "checkpoint",
            {"snapshot": snapshot, "checksum": checksum(snapshot), "version": 1},
        )
