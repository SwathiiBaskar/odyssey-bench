# Investigation planning

The initial DAG discovers datasets, participants, sessions and observations. The policy validates the objective against discovered resources and sorts matching observations deterministically. Each branch checks quality, verifies the artifact, checks modality capabilities, requests a compatible analysis, inspects its result and uncertainty, checks lineage, registers evidence and traces it.

Branches expand as results arrive. Failed, obsolete or low-coverage observations do not schedule downstream analysis. Missing modalities, analysis limits and unsupported requests are recorded as warnings. Plan versions preserve task snapshots and the reason for each expansion or review. Tasks retain dependency identifiers, status, attempts, rationale and tool references. Cycles and missing dependencies are rejected.

Final synthesis checks actual artifacts and evidence. A run with no usable findings is blocked. Longitudinal comparisons require the same participant, dataset, modality, method, configuration and node pair across at least two sessions. They are descriptive estimates without a change significance test.


## Active experiment selection

The policy filters infeasible, repeated and unaffordable actions before ranking. It records qualitative discrimination, cost, risk, budget state and deterministic rationale separately.
