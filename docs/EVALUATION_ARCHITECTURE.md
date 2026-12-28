# Increment 9 architecture

Evaluation records use their own SQLite database and sealed artifact directory under the configured data root. Public scenario manifests and private truth have separate record types and files. Benchmark orchestration calls the investigator runtime, then the evaluator, and persists result links. The public API serves artifacts and replay metadata. The front-end Evaluation and Benchmark sections use only those APIs.

The evaluator is deliberately absent from the registered investigator tool gateway. Storage separation is not equivalent to an OS security boundary; see `ORACLE_ISOLATION.md`.
