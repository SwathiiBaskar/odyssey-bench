# Data model

Pydantic models define datasets, cohorts, participants, sessions, regions, observations and world configurations. Origins distinguish REAL_SOURCE, SYNTHETIC, DERIVED and SIMULATED_OBSERVATION.

A real participant ID combines dataset ID and original BIDS participant ID. Sessions refer to their owning participant. An unlabelled session represents files without a BIDS session entity and does not establish an acquisition date.

A region retains its atlas label index, network, hemisphere, centroid space and source reference. Parent IDs identify navigation groups derived from atlas labels.

World manifests store configuration, generator version, seeds, participant records and spectral radii. Arrays live in separate compressed NPZ archives. Matrix rows are targets and columns are sources for directed dynamics. Activity arrays are region by time.

Observation is a forward-compatible contract. No simulated acquisition or agent observation implementation is included. Imported file references carry acquisition sidecar values and source paths.

## Increment 2

ObservationArtifact records the derived artifact version, acquisition identity, source hashes, processing configuration, modality-specific axes, quality and uncertainty. Acquisitions preserve BIDS entities and source metadata. Arrays are stored separately from SQLite and accessed in bounded windows. See OBSERVATION_SCHEMA.md for file names and missing-data semantics.

## Longitudinal records

SQLite tables `long_worlds`, `long_snapshots`, `sim_observations`, `long_comparisons` and `observation_lineage` extend the existing store. Snapshots reference immutable array files under `data/longitudinal`. Simulated signal files live under `data/simulated_observations`. QC reports live under `data/quality_reports`. Session and participant identifiers are stable within a world. Observation lineage records parent and source references, configuration, quality and checksums.
# Analysis run records

An analysis run references observation IDs, source file hashes, configuration, software and method versions, atlas, participant, session, status and artifact checksums. Numerical arrays are stored in per-run NumPy archives. Identical inputs and configuration reuse the content-addressed run. Missing values are represented by NaN on disk and null in JSON.


## Scientific evidence records

The eg_nodes table holds typed canonical references and immutable metadata. eg_states stores current status. eg_edges holds directed relationships and eg_retired preserves retired links. eg_audit, eg_operations and eg_queue store audit entries, correction results and review items. eg_migrations records schema version 1. Source arrays remain in the existing artifact stores. See EVIDENCE_ONTOLOGY.md and PROVENANCE_MODEL.md.


## Increment 6 persistence

`investigator.sqlite3` contains `runs` snapshots and `records` indexed by investigation, kind and scope. Record kinds include objectives, plans, events, decisions, tool calls, memory, checkpoints and reports. Checkpoints and reports include checksums. Analysis arrays and graph nodes retain their existing storage contracts. See [agent memory](AGENT_MEMORY.md).


## Increment 7

Increment 7 adds reasoning_sets and reasoning_records in metadata.sqlite3. Records reference existing hypothesis versions and evidence nodes. The set fingerprint includes the policy and scoped source projections.

## Active experiment records

Candidate, decision, budget ledger, execution, actual outcome and active round are persistent investigator records. Prediction and observation fields remain distinct. Environment observation IDs, analysis IDs and evidence graph node IDs preserve lineage.
