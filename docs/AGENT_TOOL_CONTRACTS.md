# Agent tool contracts

Inspect the current registry with `GET /api/agents/reference-investigator/capabilities`. Each tool describes its identifier, input JSON schema, output JSON schema, permission, modalities, prerequisites, idempotency and timeout. Inputs reject unknown fields. Tool results contain status, data, warnings, error and provenance.

Statuses include SUCCESS, SUCCESS_WITH_WARNINGS, PARTIAL, NOT_AVAILABLE, NOT_ESTIMABLE, INVALID_INPUT, RESOURCE_LIMIT, TIMEOUT, RETRYABLE_FAILURE and NON_RETRYABLE_FAILURE.

Discovery tools expose projected dataset, cohort, participant, session and observation records. Observation tools verify artifacts and report coverage and lineage. Analysis requests invoke the existing analysis service in a bounded subprocess. Result tools verify persisted artifact checksums and return estimates and uncertainty. Evidence tools query permitted node types, register or reuse derived evidence and return filtered provenance. Management tools persist notes, decisions, checkpoints and validated reports.

The runtime records tool inputs, selection reasons, attempts, duration and results. Retryable failures receive at most one retry when the tool is idempotent and budget remains. An interrupted non-idempotent call cannot be replayed automatically. Metadata and graph calls use a bounded executor; a timed-out call may finish in the background. Evidence registration is serialized and reuses current evidence for the same artifact.

