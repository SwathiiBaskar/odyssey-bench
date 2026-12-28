# Experiment Budgets

Each investigation stores configured dimensions for experiment, acquisition, processing, storage and tools, plus a maximum experiment count and minimum discrimination threshold. Values are resource units for this simulator, not dollars or wall-clock estimates.

Before execution, a reservation is written to the existing SQLite investigation store inside `BEGIN IMMEDIATE`. Each reservation has an idempotency key, candidate ID and per-dimension amounts. The ledger is read back to calculate `remaining = allocation - committed - reserved`. A concurrent reservation that would exceed any configured dimension is rejected.

A successful run commits its reserved resource units. A failed or interrupted run records a 10 percent failure charge. The ledger remains queryable and records are persisted with the investigation. Repeating a request with the same idempotency key returns the existing execution/reservation.

The live budget scenario allocated six experiment units, committed four for an acquisition, retained two, and returned `LOW_EXPECTED_INFORMATION_VALUE` because no remaining candidate met both affordability and the configured discrimination threshold. This validates route-level budget accounting in the current runtime. It is not a claim of process-kill recovery for a partially executing experiment.
