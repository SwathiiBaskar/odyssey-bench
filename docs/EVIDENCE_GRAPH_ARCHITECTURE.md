# Scientific evidence graph architecture

The graph is a separate scientific knowledge layer. Neural connectivity matrices describe estimated or simulated connections between regions. Evidence edges describe lineage, interpretation and review between scientific records. Matrix entries are never promoted automatically to scientific claims.

The graph shares the local metadata.sqlite3 database with earlier increments. The eg_nodes and eg_edges tables store immutable records, eg_states stores current status, eg_retired preserves retired relationships, eg_audit records changes, eg_operations records corrections and eg_queue records reviews. The eg_migrations table records schema version 1. Foreign keys and unique constraints protect references. Transactions use BEGIN IMMEDIATE. IDs for imported objects derive from typed canonical references; user registrations have unique IDs.

Source services are projected by POST /api/evidence-graph/sync and on summary access. Synchronization is idempotent. Analysis results are registered only for completed runs. Graph records hold references and metadata, while arrays remain in their original stores. No automatic inference or truth adjudication runs.

See EVIDENCE_ONTOLOGY.md for edge direction and PROVENANCE_MODEL.md for reference boundaries.
