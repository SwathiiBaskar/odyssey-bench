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

