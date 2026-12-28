# Research report format

Reports are persisted with an identifier, version, timestamp, objective, status, investigated population, data sources, quality findings, analysis configurations, descriptive findings, uncertainty, limitations, evidence and provenance references, unresolved questions, decision references, plan versions, budgets, termination reason, policy version, reproducibility details and checksum.

Findings identify their observation and analysis artifacts. Functional estimates describe a finite first-window pair and preserve method and uncertainty. Signal-only results do not imply connectivity. Longitudinal comparisons are stored in the reproducibility section and compare compatible pairs only. Synthetic and real sources remain separately labelled. No causal or anatomical claim is inferred from functional association.

The checksum is SHA-256 over canonical JSON excluding the checksum field. Reports are immutable snapshots; timestamps and identifiers can differ across reruns. Estimator inputs, configuration, software and seeds identify reproducible analysis runs. Export with `GET /api/investigations/{id}/report/export?format=markdown` or `format=json`.

