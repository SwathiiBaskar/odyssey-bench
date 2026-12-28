import hashlib
import json
import numpy as np
from .atlas import regions
from .models import WorldConfig, Participant, Session, Origin, Cohort

VERSION = "1.0.0"

def seed_value(*parts: int) -> int:
    return int(np.random.SeedSequence(parts).generate_state(1)[0])

def world_id(config: WorldConfig) -> str:
    payload = json.dumps({"version": VERSION, "config": config.model_dump()}, sort_keys=True)
    return "w-" + hashlib.sha256(payload.encode()).hexdigest()[:16]

def stabilize(a: np.ndarray, limit: float = 0.85) -> tuple[np.ndarray, float]:
    radius = float(np.max(np.abs(np.linalg.eigvals(a))))
    if radius > limit:
        a = a * (limit / radius)
    return a, float(np.max(np.abs(np.linalg.eigvals(a))))

def generate(config: WorldConfig) -> tuple[dict, dict[str, np.ndarray]]:
    wid = world_id(config)
    ids = [r.region_id for r in regions()[:config.regions]]
    topology_seed = seed_value(config.seed, 1)
    dynamics_seed = seed_value(config.seed, 2)
    topology = np.random.default_rng(topology_seed)
    n = len(ids)
    upper = np.triu(topology.random((n,n)) < config.structural_density, 1)
    weights = np.triu(topology.uniform(0.2, 1.0, (n,n)), 1) * upper
    structural = weights + weights.T
    arrays = {}
    participants = []
    descriptors = []
    for p in range(config.participants):
        ps = seed_value(config.seed, 3, p)
        rng = np.random.default_rng(ps)
        jitter = rng.uniform(0.8, 1.2, (n,n))
        s = structural * ((jitter + jitter.T) / 2)
        # Directed dynamics sampled independently of structural edge presence.
        a = rng.normal(0, 0.12, (n,n)) * (rng.random((n,n)) < config.structural_density)
        np.fill_diagonal(a, rng.uniform(0.25, 0.50, n))
        a, _ = stabilize(a)
        pid = f"{wid}-p{p+1:02}"
        sessions = []
        radii = []
        for t in range(config.sessions):
            ss = seed_value(dynamics_seed, p, t)
            srng = np.random.default_rng(ss)
            at, radius = stabilize(a + srng.normal(0, 0.012, (n,n)) * (a != 0))
            x = np.zeros((n, config.time_steps), dtype=np.float64)
            x[:,0] = srng.normal(0, config.process_noise, n)
            for k in range(1, config.time_steps):
                x[:,k] = at @ x[:,k-1] + srng.normal(0, config.process_noise, n)
            key = f"p{p+1:02}_s{t+1:02}"
            arrays[key+"_structure"] = s
            arrays[key+"_effective"] = at
            arrays[key+"_activity"] = x
            sid = f"{pid}-s{t+1:02}"
            sessions.append(Session(session_id=sid, participant_id=pid, session_number=t+1,
                origin=Origin.SYNTHETIC, acquisition_protocol="Region-level simulation"))
            radii.append(radius)
        participants.append(Participant(participant_id=pid, source_participant_id=f"p{p+1:02}",
            cohort_id=wid, origin=Origin.SYNTHETIC, sessions=sessions))
        descriptors.append({"participant_id":pid, "participant_seed":ps, "spectral_radii":radii})
    cohort = Cohort(cohort_id=wid, cohort_name=f"Synthetic {wid}", description="Simulated neural world",
        cohort_type="synthetic", participant_ids=[p.participant_id for p in participants],
        provenance={"generator_version":VERSION, "world_id":wid})
    manifest = {"world_id":wid, "generator_version":VERSION, "origin":Origin.SYNTHETIC.value,
        "config":config.model_dump(), "root_seed":config.seed, "graph_seed":topology_seed,
        "latent_dynamics_seed":dynamics_seed, "region_ids":ids, "descriptors":descriptors,
        "participants":[p.model_dump(mode="json") for p in participants], "cohort":cohort.model_dump(mode="json")}
    return manifest, arrays

