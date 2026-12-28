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

