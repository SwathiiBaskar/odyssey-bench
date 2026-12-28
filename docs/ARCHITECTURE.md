# Architecture

The React application accesses a FastAPI service through the Vite development proxy. The service uses SQLite for entity and run metadata. Numeric simulator arrays are stored in compressed NumPy archives under data/ground_truth. Imported raw files stay at their original paths.

The registry describes public sources before any import. Local BIDS ingestion creates source-namespaced participants and sessions and records file references. Synthetic participants belong to a world-specific cohort.

The simulator inspection endpoints deliberately return ground truth for researchers. There is no agent observation interface in this increment. A future agent must receive a separate observation-only interface that cannot call inspection routes or read ground-truth storage. This prototype does not enforce process-level isolation.

World generation uses separate seeded streams for topology, participant parameters and session dynamics. A content-derived world ID includes the generator version and complete configuration. Creation timestamps are recorded at persistence time and are excluded from deterministic simulation output.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | /api/health | Service status |
| GET | /api/datasets | Catalogue and imported datasets |
| GET | /api/datasets/{dataset_id} | Metadata and local file references |
| GET | /api/cohorts | Loaded cohorts |
| GET | /api/participants | Loaded participants |
| GET | /api/participants/{participant_id} | Participant detail |
| GET | /api/participants/{participant_id}/sessions | Associated sessions |
| GET | /api/atlas/regions | Parcel subset, optional hemisphere and network filters |
| GET | /api/atlas/regions/{region_id} | Parcel detail |
| GET | /api/atlas/tree | Navigation children for optional parent_id |
| POST | /api/worlds/generate | Generate or retrieve a world from a config object |
| GET | /api/worlds | Persisted world manifests |
| GET | /api/worlds/{world_id} | World manifest |
| GET | /api/worlds/{world_id}/structure | Simulator structural matrix |
| GET | /api/worlds/{world_id}/effective-connectivity | Simulator transition matrix |
| GET | /api/worlds/{world_id}/latent-activity | Simulator region-by-time trajectories |

Inspection routes accept one-based participant and session query parameters. Unknown IDs return 404 and invalid configurations or indices return 422.

## Observation layer

The existing SQLite store now also records acquisitions, derived observations and local jobs. File-backed arrays are served in bounded windows. BIDS discovery and the fMRI processor use the existing atlas IDs. The separate EEG reader uses sensor IDs. The Real Observations Lab shares the existing React shell and obtains its signals and provenance from the API. See MULTIMODAL_ACQUISITION.md and OBSERVATION_SCHEMA.md.

## Increment 3

The longitudinal generator extends the existing atlas and world registry. `long_engine` computes deterministic state and measurements, `long_store` persists schedules and snapshots, and `long_routes` exposes controls and inspection. SQLite holds metadata and content-addressed NumPy files hold arrays. The real-data QC module creates separate derivatives. The React Environment Lab consumes these APIs. Inspection endpoints expose synthetic truth for researchers. Observation endpoints carry measured signals. The local server has no authentication or isolation suitable for an autonomous agent.
# Increment 4 analysis layer

The observation-only analysis service reads immutable artifacts through an input adapter. Modality-specific processing feeds quality assessment, functional estimation, optional regional VAR and synthetic state reconstruction. Versioned NumPy artifacts and SQLite run metadata are exposed through the analysis API. The Scientific Analysis dashboard consumes those results. Simulator truth inspection remains separate.


## Increment 5 evidence layer

The scientific evidence graph uses separate typed tables and API contracts in the existing metadata database. A source projection service registers references to observations, analyses, source records and experimental comparisons. Knowledge and evidence services preserve versions and explicit interpretations. The invalidation service traverses persisted dependencies in a transaction and records reviews and audit events. The Scientific Evidence dashboard uses these endpoints. See EVIDENCE_GRAPH_ARCHITECTURE.md.


## Increment 6 investigator

The policy expands a dependency-aware task graph from validated observation-facing tool results. The runtime manages lifecycle, resource limits, receipts and checkpoints. The scientific services remain responsible for estimation and evidence registration. See [agent architecture](AGENT_ARCHITECTURE.md).


## Increment 7

The investigator schedules a reasoning task after synthesis. The reasoning service uses the existing evidence graph and stores typed records in the metadata SQLite database. See REASONING_ARCHITECTURE.md.

## Active experiment loop

The active investigation service consumes Increment 7 hypothesis sets and extends the existing investigator store. It ranks persisted candidates, reserves resource units atomically, calls the longitudinal simulator, runs derived observations through the existing analysis service and registers provenance in the existing evidence graph.

## Increment 9: Independent evaluation and reproducible benchmarks

The application now exposes sealed synthetic scenario evaluation, persistent benchmark runs, manifests, trajectories, replay, multidimensional leaderboard profiles and report exports. The evaluator runs after terminal investigation states and is not available through the investigator tool gateway. See `docs/INCREMENT_9_EVALUATION.md` and `docs/ORACLE_ISOLATION.md` for score validity and isolation limits.
