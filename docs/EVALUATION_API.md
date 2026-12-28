# Evaluation API and storage

Routes under `/api/evaluation` perform post-run evaluation, list metric definitions/results, expose provenance, and export JSON, Markdown, CSV or HTML. `/api/benchmark` provides agents, public scenario manifests, benchmark runs, trials, aggregate, paired comparison, leaderboard, Pareto eligibility, and report exports. `/api/runs/{id}` provides manifests, trajectories, reproducibility metadata and replay.

Scenario family, event truth, hidden labels and arrays are omitted from public scenario responses. A sealed summary is disclosed only after an evaluation exists. Investigator tools do not expose evaluator routes. Evaluation metadata and sealed artifacts use a dedicated evaluation store.

See `INCREMENT_9_EVALUATION.md` for metric definitions and validity limits. API payloads are versioned through evaluator, metric schema, scenario and runner version fields.
