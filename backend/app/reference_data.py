"""Explicit reference-scenario provisioning for the application, outside the agent."""

from .long_models import LongConfig, LongCreate
from .long_store import LongStore


def prepare_longitudinal(catalog, root):
    for session in catalog["sessions"]:
        if session.get("quality_status") not in ("missing", "dropout", "withdrawn"):
            continue
        records = [
            o
            for o in catalog["observations"]
            if o["dataset_id"] == session.get("dataset_id")
            and o["participant_id"] == session["participant_id"]
            and o["modality"] == "fMRI"
            and o["version_status"] not in ("STALE", "INVALIDATED", "SUPERSEDED", "WITHDRAWN")
        ]
        if len({o["session_id"] for o in records}) >= 2:
            return
    # Reuse the simulator's existing reference schedule. The agent sees public manifests only.
    LongStore(root).create(
        LongCreate(
            config=LongConfig(seed=62406, participants=2, sessions=3, regions=4, time_steps=80),
            demo_schedule=True,
            initial_sessions=3,
        )
    )
