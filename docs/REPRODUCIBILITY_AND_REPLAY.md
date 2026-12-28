# Reproducibility and replay

For each completed benchmark trial, the manifest links the immutable scenario, generator/config/seed/event hashes, agent identity/version/policy and objective hash, tool registry hash, analysis/evaluator/schema versions, observed artifact checksums, final world snapshot, report checksum, action trajectory and lock/dependency hash. The trajectory records ordered decisions, tool calls, memory, checkpoints, active experiment executions, outcomes and budget ledger references.

Environment replay invokes the persisted simulator replay and reports match/divergence. Investigation replay creates a new run from the stored objective and therefore has a distinct trajectory. A deterministic seed and manifests support reproduction but do not promise cross-platform bitwise equivalence. Failed or partial trials remain in records and aggregation.
