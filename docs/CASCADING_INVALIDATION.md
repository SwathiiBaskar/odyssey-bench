# Cascading invalidation

Select an observation version, analysis result, evidence item or processing operation and provide a correction and reason. Preview traverses reverse technical dependencies and forward scientific interpretations. It also follows explicit knowledge dependencies. Each affected object includes a shortest recorded path and its proposed status.

Execution requires the preview token. A changed dependency set or source status requires a new preview. One SQLite transaction records the operation, status transitions, replacement where applicable, audit records and pending reassessment entries. Repeating the same correction returns its original operation. A corrected observation creates a metadata annotation version and preserves the original signal artifact. Other correctable sources are invalidated in place through their status overlay.

Derived artifacts become STALE and affected knowledge versions become REQUIRES_REASSESSMENT. Reviewers can mark queue entries reviewed with a reason. Reviewing a queue entry does not automatically resolve a scientific conclusion or recompute an analysis. Recompute and revise explicitly when needed.
