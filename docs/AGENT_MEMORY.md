# Persistent agent memory

SQLite stores run snapshots and append-oriented records for events, decisions, tool calls, plan versions, checkpoints, memory and reports. Working memory is the current run snapshot. Episodic memory is the run history. Scientific references link observations, sessions, participants, analyses and evidence to their recorded tool calls.

`GET /api/memory/search?participant_id=...` retrieves scoped history. Add a session identifier or investigation identifier to narrow it. An unscoped search returns no records. Observation checksums and evidence status are checked when memory is displayed. Stale references remain visible as history and are never promoted to current evidence.

On restart, active runs become PAUSED. Resume checks the checkpoint checksum, policy version, input versions, analysis artifacts and evidence status. Completed tasks and recorded idempotent receipts are reused. An obsolete input or evidence requires a new investigation. Checkpoints contain full snapshots and checksums. There is no embedding store or cross-participant inference.



## Increment 7

Reasoning sets are referenced in investigation memory. Their assessments and versions remain in the graph database. Reassessment checks obsolete evidence and preserves earlier records.
