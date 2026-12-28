# Graph API

All routes use the /api prefix. Interactive schemas are available at /docs on the API server.

| Method | Route | Purpose |
| --- | --- | --- |
| POST | /evidence-graph/sync | Project recorded source references |
| GET | /evidence-graph/summary | Sync and return counts and ontology |
| GET | /evidence-graph/nodes | Filter by type and search, with limit and offset |
| GET | /evidence-graph/nodes/{id} | Inspect a node |
| GET | /evidence-graph/edges | Filter active edges by node or relation |
| GET | /evidence-graph/edges/{id} | Inspect an edge and retirement |
| POST | /evidence-graph/edges | Register an allowed manual relationship |
| POST | /evidence-graph/edges/{id}/retire | Retire a manual relationship |
| GET | /evidence-graph/neighborhood/{id} | Bounded graph at depth 1 to 3 |
| GET | /evidence-graph/trace/{id} | Backward or forward traversal |
| GET | /evidence-graph/resolve/{id} | Check reference availability |
| POST, GET | /evidence | Register or list evidence |
| GET | /evidence/{id} | Inspect evidence |
| GET | /evidence/{id}/lineage | Trace evidence sources |
| GET | /evidence/{id}/dependents | Trace downstream objects |
| GET | /evidence/{id}/independence | Inspect ancestry or compare with other |
| POST | /evidence-graph/link-evidence | Link SUPPORTS, CONTRADICTS or QUALIFIES |
| POST, GET | /hypotheses and /claims | Register or list knowledge roots |
| GET | /hypotheses/{id} and /claims/{id} | Inspect current version |
| GET | /hypotheses/{id}/history and /claims/{id}/history | Inspect versions |
| GET | /hypotheses/{id}/evidence and /claims/{id}/evidence | List interpretations |
| POST | /hypotheses/{id}/versions and /claims/{id}/versions | Revise with expected_version |
| POST | /hypotheses/{id}/status and /claims/{id}/status | Review status |
| POST | /evidence-graph/invalidation/preview | Preview correction |
| POST | /evidence-graph/invalidation/execute | Execute with preview_token |
| GET | /evidence-graph/invalidation/{id} | Inspect correction operation |
| GET | /evidence-graph/affected-claims/{id} and /evidence-graph/affected-hypotheses/{id} | Preview affected knowledge |
| GET | /evidence-graph/reassessment-queue | List reviews |
| POST | /evidence-graph/reassessment-queue/{id}/review | Record review |
| GET | /evidence-graph/audit and /evidence-graph/audit/{id} | Filter or inspect audit |
| POST | /evidence-graph/demo | Run the opt-in synthetic demonstration |

Example creation body

~~~json
{"label":"Scoped hypothesis","text":"The recorded association exceeds the specified threshold.","limitations":["Exploratory"]}
~~~

Revision bodies contain content, expected_version, reason and optional trigger_evidence. Evidence bodies contain source_node_id, evidence_type and description. Corrections contain node_id, correction, reason and actor. Invalid contracts return 422, missing objects 404, and stale revisions or previews 409.

Additional routes include POST and GET /evidence-collections and GET /evidence/{id}/history. Collection membership is recorded as PART_OF.

Evidence may reference multiple same-participant, same-modality sources using additional_source_node_ids. Each source receives its own DERIVED_FROM edge. The recorded scope includes all input observations and sessions.
