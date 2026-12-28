"""Public projection of elapsed session availability for observation clients."""

import json
import sqlite3
from pathlib import Path


def refresh_observed_sessions(root, world_id=None):
    """Project only completed acquisition windows. Future schedules and truth are excluded."""
    path = Path(root) / "metadata.sqlite3"
    if not path.exists():
        return
    with sqlite3.connect(path, timeout=30) as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS observed_sessions (id TEXT PRIMARY KEY, dataset_id TEXT NOT NULL, document TEXT NOT NULL)"
        )
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='long_snapshots'"
        ).fetchone():
            return
        # Select public session fields only. Simulator parameters, events and truth are never selected.
        rows = db.execute(
            """
            SELECT w.id, json_extract(j.value,'$.session_id'), json_extract(j.value,'$.participant_id'),
              json_extract(j.value,'$.session_index'), json_extract(j.value,'$.status'),
              json_extract(j.value,'$.modalities.fMRI'), json_extract(j.value,'$.modalities.EEG'),
              json_extract(j.value,'$.end'),
              (SELECT json_group_array(json_extract(o.value,'$.observation_id'))
               FROM json_each(s.document,'$.observations') o
               WHERE json_extract(o.value,'$.session_id')=json_extract(j.value,'$.session_id'))
            FROM long_worlds w JOIN long_snapshots s
              ON s.id=w.id || ':' || json_extract(w.document,'$.snapshot_id'),
              json_each(s.document,'$.sessions') j
            WHERE json_extract(j.value,'$.end') <= json_extract(s.document,'$.clock')
              AND (? IS NULL OR w.id=?)
        """,
            (world_id, world_id),
        ).fetchall()
        if world_id:
            db.execute("DELETE FROM observed_sessions WHERE dataset_id=?", (world_id,))
        else:
            db.execute("DELETE FROM observed_sessions")
        for wid, sid, pid, index, status, fmri, eeg, end, observation_ids in rows:
            item = {
                "session_id": sid,
                "participant_id": pid,
                "dataset_id": wid,
                "cohort_id": wid,
                "session_number": index,
                "quality_status": status,
                "observed_until": end,
                "modality_status": {"fMRI": fmri, "EEG": eeg},
                "observation_ids": json.loads(observation_ids),
            }
            db.execute(
                "INSERT OR REPLACE INTO observed_sessions VALUES (?,?,?)", (sid, wid, json.dumps(item))
            )
