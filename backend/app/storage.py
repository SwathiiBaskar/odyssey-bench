import json
import sqlite3
from pathlib import Path
from datetime import datetime, timezone
import numpy as np
from .models import resolved_data_dir, WorldConfig, Participant, Cohort, Dataset
from .world import generate, world_id

class Store:
    def __init__(self, root: Path | None = None):
        self.root = root or resolved_data_dir()
        self.root.mkdir(parents=True, exist_ok=True)
        self.truth = self.root / "ground_truth"
        self.truth.mkdir(exist_ok=True)
        self.db = self.root / "metadata.sqlite3"
        with self.connect() as c:
            c.executescript("""
            CREATE TABLE IF NOT EXISTS worlds (id TEXT PRIMARY KEY, document TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS imports (id TEXT PRIMARY KEY, document TEXT NOT NULL);
            """)

    def connect(self):
        return sqlite3.connect(self.db, timeout=30)

    def save_world(self, config: WorldConfig) -> dict:
        wid = world_id(config)
        existing = self.get_world(wid)
        if existing:
            return existing
        manifest, arrays = generate(config)
        manifest["created_at"] = datetime.now(timezone.utc).isoformat()
        # The archive is deliberately outside the metadata database.
        with self.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT document FROM worlds WHERE id=?", (wid,)).fetchone()
            if row:
                return json.loads(row[0])
            np.savez_compressed(self.truth / (wid+".npz"), **arrays)
            c.execute("INSERT INTO worlds VALUES (?,?)", (wid,json.dumps(manifest)))
        return manifest

    def get_world(self, wid: str) -> dict | None:
        with self.connect() as c:
            row = c.execute("SELECT document FROM worlds WHERE id=?", (wid,)).fetchone()
        return json.loads(row[0]) if row else None

    def worlds(self) -> list[dict]:
        with self.connect() as c:
            rows = c.execute("SELECT document FROM worlds ORDER BY id").fetchall()
        return [json.loads(r[0]) for r in rows]

    def array(self, wid: str, p: int, s: int, kind: str):
        with np.load(self.truth / (wid+".npz"), allow_pickle=False) as archive:
            return archive[f"p{p:02}_s{s:02}_{kind}"].tolist()

    def save_import(self, dataset: Dataset, cohort: Cohort, participants: list[Participant], files: list[dict]):
        doc = {"dataset":dataset.model_dump(mode="json"), "cohort":cohort.model_dump(mode="json"),
               "participants":[p.model_dump(mode="json") for p in participants], "files":files}
        with self.connect() as c:
            c.execute("INSERT OR REPLACE INTO imports VALUES (?,?)", (dataset.dataset_id,json.dumps(doc)))

    def imports(self) -> list[dict]:
        with self.connect() as c:
            rows = c.execute("SELECT document FROM imports ORDER BY id").fetchall()
        return [json.loads(r[0]) for r in rows]

    def participants(self) -> list[dict]:
        return [p for w in self.worlds() for p in w["participants"]] + [
            p for d in self.imports() for p in d["participants"]]

    def cohorts(self) -> list[dict]:
        return [w["cohort"] for w in self.worlds()] + [d["cohort"] for d in self.imports()]

