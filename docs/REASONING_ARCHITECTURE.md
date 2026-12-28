# Scientific reasoning architecture

The existing investigator schedules a reasoning task after findings synthesis and before report persistence. The registered `reason_investigation` adapter loads the scoped run and invokes the reasoning service. The runtime retains control of execution, budgets and recovery. The service interprets existing estimates and uses the Increment 5 graph for hypothesis versions and evidence links.

The service stores hypothesis sets and typed reasoning records in the platform metadata SQLite database. Schema creation is additive. Graph nodes, relationships, assessments and revision records are committed together under the graph transaction. Records reference graph versions and evidence using foreign keys. The set fingerprint includes the investigation, source projections and policy configuration, so repeated generation reuses the set.

The policy is deterministic and provider independent. It groups by participant, dataset, modality, task, estimator, configuration and sampling units. It never joins independent EEG and fMRI participants. The selected pair is exploratory and is chosen from actual compatible estimates. No signal processing or simulator truth is used by the reasoner.

The API lives under `/api/reasoning` and `/api/investigations/{id}/reasoning`. The workspace provides hypothesis comparison, evidence matrix, predictions, source dependence, uncertainty, causal assumptions, abstention and version history. Reports link to the persisted set.

## Experiment feedback

Usable synthetic experiment observations pass through the existing analysis and evidence graph services. The existing reasoning service creates a scoped set from the computed analyses. Uncalibrated predictions remain qualitative.
