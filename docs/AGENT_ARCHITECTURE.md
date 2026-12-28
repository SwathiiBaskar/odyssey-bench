# Agent architecture

The reference investigator is a deterministic Python policy. Its inputs are a typed objective and validated tool results. No external model, credentials or network service is required.

## Layers
- `investigator.policy` owns scientific selection, task expansion and coverage decisions.
- `investigator.runtime` owns execution, transitions, budgets, retries, controls and checkpoints.
- `investigator.tools.Gateway` is the allowlisted adapter boundary to observation, analysis and evidence services.
- `investigator.store` persists runs and records in a separate SQLite database under the configured data directory.
- `investigator.interfaces.InvestigatorPolicy` defines the replaceable policy interface. Scientific synthesis and report construction live in `investigator.synthesis`.

The policy proposes tasks and consumes typed results. The runtime selects dependency-ready tasks in execution order. A future policy can implement the same task and result interfaces. Scientific estimators remain in Increment 4 and graph operations in Increment 5.

## Objective
Title and scientific question are required. Dataset, cohort, participant, session and observation identifiers narrow the scope by intersection. Empty selectors mean all available records. Modalities and requested outputs constrain selection. Resource limits bound tools, analyses, steps and elapsed active time. The seed configures estimator randomness. Full recordings are supported. Spatial subsets and unknown constraints are rejected by validation. Origin constraints accept `real_only` or `synthetic_only`.

The investigator creates descriptive findings only from completed persisted artifacts with current evidence and traceable provenance. It does not adjudicate hypotheses or perform causal discovery.

The platform projects elapsed session availability into `observed_sessions`. The investigator reads this public projection and can identify missing completed visits. Future sessions and event schedules are excluded. Scenario C may provision the existing simulator's reference schedule on explicit launch when no suitable local example exists.



## Increment 7

The registered reason_investigation tool runs after findings synthesis. It persists a reasoning set and returns its identifier and comparison outcome. The runtime retains budget, lifecycle and audit control.

## Active planning

The active investigation layer extends the existing investigator and consumes Increment 7 reasoning sets. It calls registered application services and the existing simulator. It does not access hidden simulator arrays.

## Increment 9: Independent evaluation and reproducible benchmarks

The application now exposes sealed synthetic scenario evaluation, persistent benchmark runs, manifests, trajectories, replay, multidimensional leaderboard profiles and report exports. The evaluator runs after terminal investigation states and is not available through the investigator tool gateway. See `docs/INCREMENT_9_EVALUATION.md` and `docs/ORACLE_ISOLATION.md` for score validity and isolation limits.
