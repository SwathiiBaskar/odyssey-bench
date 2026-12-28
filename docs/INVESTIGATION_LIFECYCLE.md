# Investigation lifecycle

Create an objective with `POST /api/investigations`, then start it with `POST /api/investigations/{id}/start`. The API returns promptly while a background worker executes. State is persisted before and after tool calls.

The normal path is CREATED → INITIALIZING → DISCOVERING → PLANNING → EXECUTING. Tool results enter EVALUATING_TOOL_RESULTS and may enter REPLANNING. Synthesis and reporting lead to COMPLETED, COMPLETED_WITH_WARNINGS or BLOCKED. Runtime errors lead to FAILED. Pause and cancel requests are observed between tool calls. PAUSED runs can resume after revalidation. CANCELLED runs cannot resume.

Tool and analysis budgets are charged before invocation. Steps and active runtime are bounded. Final synthesis and report persistence remain available after a limit is reached. A worker interruption can replay an idempotent call whose receipt was never completed. The analysis service uses content-addressed run identifiers.

The worker is designed for one API server process. Use one Uvicorn worker for this increment. A distributed lease and external queue are deferred.

