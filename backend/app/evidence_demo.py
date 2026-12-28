"""Opt-in longitudinal method-sensitivity demonstration using recorded observations."""

import json
import threading

import numpy as np

from .long_models import LongConfig, LongCreate
from .long_store import LongStore
from .analysis_models import AnalysisConfig, AnalysisRequest
from .analysis_service import AnalysisStore, run_analysis
from .evidence_schema import (
    N,
    Relation as R,
    KnowledgeInput,
    EvidenceInput,
    Revision,
    Correction,
    ExecuteCorrection,
)
from .evidence_repository import Graph, stable
from .evidence_provenance import sync, ref
from .evidence_knowledge import create_knowledge, register_evidence, revise
from .evidence_invalidation import preview, execute

LOCK = threading.Lock()
KEY = "longitudinal-method-sensitivity-v1"


def run_demo():
    with LOCK:
        g = Graph()
        with g.transaction() as db:
            db.execute("CREATE TABLE IF NOT EXISTS eg_demos (id TEXT PRIMARY KEY, doc TEXT NOT NULL)")
            old = db.execute("SELECT doc FROM eg_demos WHERE id=?", (KEY,)).fetchone()
            if old:
                return json.loads(old[0])
        store = LongStore(g.root)
        world = store.create(
            LongCreate(
                config=LongConfig(seed=271828, participants=1, sessions=2, regions=4, time_steps=96),
                demo_schedule=False,
                initial_sessions=2,
            )
        )
        obs = sorted(
            (
                o
                for o in store.all_docs("sim_observations")
                if o["world_id"] == world["world_id"] and o["modality"] == "fMRI"
            ),
            key=lambda o: o["session_id"],
        )
        if len(obs) != 2:
            raise ValueError("Demonstration requires two recorded sessions")
        a = AnalysisStore(g.root)
        methods = ("pearson", "spearman")
        runs = [
            [
                run_analysis(
                    AnalysisRequest(
                        observation_id=o["observation_id"],
                        config=AnalysisConfig(functional=m, bootstrap=0, effective=False, latent=False),
                    ),
                    a,
                )
                for o in obs
            ]
            for m in methods
        ]
        if any(not r["status"].startswith("COMPLETED") for pair in runs for r in pair):
            raise ValueError("Demonstration analysis failed")
        matrices = [
            [a.arrays(r["analysis_run_id"], "functional")["w0_weights"] for r in pair] for pair in runs
        ]
        changes = [pair[1] - pair[0] for pair in matrices]
        valid = np.triu(np.isfinite(changes[0]) & np.isfinite(changes[1]), 1)
        if not valid.any():
            raise ValueError("No comparable region pairs")
        diff = np.where(valid, np.abs(np.abs(changes[0]) - np.abs(changes[1])), -1)
        i, j = np.unravel_index(np.argmax(diff), diff.shape)
        values = [float(d[i, j]) for d in changes]
        magnitudes = [abs(v) for v in values]
        if abs(magnitudes[0] - magnitudes[1]) < 1e-8:
            raise ValueError("No method disagreement")
        threshold = sum(magnitudes) / 2
        labels = obs[0]["region_ids"]
        pair = f"{labels[i]} and {labels[j]}"
        sessions = f"{obs[0]['session_id']} and {obs[1]['session_id']}"
        sync(g)
        statement = f"Between {sessions}, the absolute change in correlation for {pair} exceeds {threshold:.6f} under both estimators."
        h = create_knowledge(
            g,
            N.HYPOTHESIS,
            KnowledgeInput(
                label="Demo · method sensitivity",
                text=statement,
                assumptions=["Exploratory threshold selected between observed changes."],
                limitations=["One synthetic participant; estimators target different associations."],
            ),
        )
        c = create_knowledge(
            g,
            N.CLAIM,
            KnowledgeInput(
                label="Demo · estimator comparison",
                claim_type="MODEL_DERIVED",
                text=statement,
                limitations=["Synthetic observations; no population inference."],
            ),
        )
        ev = []
        for method, pair_runs, value in zip(methods, runs, values):
            sources = [
                stable(
                    "eg",
                    N.ANALYSIS_RESULT,
                    ref("analysis_artifact", r["analysis_run_id"], artifact="functional.npz"),
                )
                for r in pair_runs
            ]
            ev.append(
                register_evidence(
                    g,
                    EvidenceInput(
                        source_node_id=sources[0],
                        additional_source_node_ids=sources[1:],
                        evidence_type="DERIVED",
                        description=f"{method}: change in {pair} = {value:.6f}; absolute threshold {threshold:.6f}.",
                    ),
                )["node_id"]
            )
        with g.transaction() as db:
            for k, value in enumerate(magnitudes):
                rel = R.SUPPORTS if value > threshold else R.CONTRADICTS
                for target in (h["current"]["node_id"], c["current"]["node_id"]):
                    g.edge(
                        db, ev[k], target, rel, "Method-specific estimate compared with threshold", "HUMAN"
                    )
        revised = revise(
            g,
            h["node_id"],
            Revision(
                expected_version=h["current"]["node_id"],
                content=KnowledgeInput(
                    label="Demo · method sensitivity",
                    text=f"Between {sessions}, Pearson and Spearman estimate changes of {values[0]:.6f} and {values[1]:.6f} for {pair}, respectively.",
                    limitations=["Method-dependent exploratory results from one synthetic participant."],
                ),
                reason="Narrow the hypothesis to the observed method-specific changes",
                trigger_evidence=ev,
            ),
        )
        with g.transaction() as db:
            for e in ev:
                g.edge(db, e, revised["node_id"], R.SUPPORTS, "Version describes both estimates", "HUMAN")
        source = stable("eg", N.OBSERVATION_VERSION, ref("observation_version", obs[0]["observation_id"]))
        correction = Correction(
            node_id=source,
            reason="Demonstrate upstream metadata review",
            correction="Review acquisition annotation; original signal remains unchanged.",
        )
        plan = preview(g, correction)
        result = execute(g, ExecuteCorrection(**correction.model_dump(), preview_token=plan["preview_token"]))
        doc = {
            "demo": KEY,
            "world_id": world["world_id"],
            "observation_ids": [o["observation_id"] for o in obs],
            "analysis_runs": [r["analysis_run_id"] for pair in runs for r in pair],
            "evidence": ev,
            "hypothesis": h["node_id"],
            "claim": c["node_id"],
            "revised_version": revised["node_id"],
            "method_values": values,
            "threshold": threshold,
            "invalidation": result["operation_id"],
            "source": source,
            "note": "Different methods use the same two observations. Correction is metadata-only.",
        }
        with g.transaction() as db:
            db.execute("INSERT INTO eg_demos VALUES (?,?)", (KEY, json.dumps(doc)))
        return doc


if __name__ == "__main__":
    print(json.dumps(run_demo(), indent=2))
