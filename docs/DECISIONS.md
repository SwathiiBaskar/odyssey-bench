# Decisions

## Local first
FastAPI, SQLite, NumPy and React keep the prototype runnable without cloud credentials. SQLite contains metadata and NumPy archives hold numerical arrays.

## Catalogue before acquisition
Catalogue entries provide provenance without silently downloading large datasets. Local imports replace the corresponding catalogue entry by identifier.

## Atlas subset
A fixed Schaefer subset provides documented labels and coordinates without requiring an atlas download at startup.

## Ground truth visibility
Researcher inspection routes are explicit. Future agent integration needs a separate restricted interface and storage access boundary.

## Scope
This increment excludes agent reasoning, memory, hypotheses, evidence graphs, active experiments, acquisition simulation and benchmarking. Planned navigation destinations show their status.

## Increment 2

The versioned OpenNeuro subset is acquired selectively. Raw registration is explicit and retains review-required status. The existing 20-parcel atlas subset preserves Increment 1 IDs. A single local worker handles CPU-heavy processing. EEG remains a separate sensor-space modality. No new agent or causal inference system is introduced.

## Increment 3 decisions

Use deterministic replay from the root configuration and event schedule to make intermediate states reproducible. Keep immutable snapshots and real-data derivatives. Use local SimpleITK rigid realignment and retain censor indices. Keep anatomical visual review pending and explicitly record unavailable distortion correction. Preserve legacy endpoints and independent real datasets.
# Increment 4 decisions

Analysis consumes observations and documented acquisition settings. Hidden simulator truth is reserved for the existing inspection interface and test fixtures. Missing data stays missing. Real neural reconstruction and anatomical estimation abstain without the necessary models and evidence.

The initial directed estimator uses regularized regional VAR with chronological model selection. Results are explicitly exploratory. Runs are content-addressed and numerical artifacts are file-backed.


## Increment 5 decisions

Use SQLite in the existing metadata database and stable references to source records. Keep content versions immutable and record status separately. Use explicit scientific interpretation edges and manual review. Require a fresh impact preview for corrections. Preserve source arrays and keep hidden simulator truth outside the evidence API. No autonomous investigator is included.


## Increment 6 decisions

Use a deterministic policy with recorded decision facts. Keep scientific decisions separate from runtime execution. Use SQLite and a single API process for durable local execution. Require current provenance before producing findings. Defer autonomous hypothesis adjudication and distributed scheduling.


## Increment 7

Increment 7 keeps reasoning deterministic and qualitative by default. Optional normal-model updates require an explicit prior, likelihood assumption and sensitivity scale. No causal discovery or autonomous experimental selection is implemented.

## Increment 8 decision

Do not label heuristic discrimination as EIG. Execute only supported synthetic observations and interventions. Use separate simulator branches for baseline, active and control conditions. Record budgets and actual observation provenance.
