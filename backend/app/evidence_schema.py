"""Scientific knowledge contracts and the directed relationship ontology."""

from enum import StrEnum
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class NodeType(StrEnum):
    DATASET = "DATASET"
    SOURCE_FILE = "SOURCE_FILE"
    COHORT = "COHORT"
    PARTICIPANT = "PARTICIPANT"
    SESSION = "SESSION"
    OBSERVATION = "OBSERVATION"
    OBSERVATION_VERSION = "OBSERVATION_VERSION"
    QUALITY_ASSESSMENT = "QUALITY_ASSESSMENT"
    PROCESSING_OPERATION = "PROCESSING_OPERATION"
    ANALYSIS_RUN = "ANALYSIS_RUN"
    ANALYSIS_RESULT = "ANALYSIS_RESULT"
    UNCERTAINTY_REPORT = "UNCERTAINTY_REPORT"
    INTERVENTION = "INTERVENTION"
    NEGATIVE_CONTROL = "NEGATIVE_CONTROL"
    EXPERIMENTAL_OUTCOME = "EXPERIMENTAL_OUTCOME"
    SIMULATION_EVENT = "SIMULATION_EVENT"
    EVIDENCE = "EVIDENCE"
    HYPOTHESIS = "HYPOTHESIS"
    HYPOTHESIS_VERSION = "HYPOTHESIS_VERSION"
    CLAIM = "CLAIM"
    CLAIM_VERSION = "CLAIM_VERSION"
    EVIDENCE_COLLECTION = "EVIDENCE_COLLECTION"


class Relation(StrEnum):
    DERIVED_FROM = "DERIVED_FROM"
    GENERATED_BY = "GENERATED_BY"
    OBSERVED_IN = "OBSERVED_IN"
    PART_OF = "PART_OF"
    USES_CONFIGURATION = "USES_CONFIGURATION"
    HAS_SOURCE = "HAS_SOURCE"
    DEPENDS_ON = "DEPENDS_ON"
    SUPPORTS = "SUPPORTS"
    CONTRADICTS = "CONTRADICTS"
    QUALIFIES = "QUALIFIES"
    ABOUT = "ABOUT"
    RESPONDED_TO = "RESPONDED_TO"
    INTERVENED_ON = "INTERVENED_ON"
    REVISES = "REVISES"
    SUPERSEDES = "SUPERSEDES"
    INVALIDATES = "INVALIDATES"
    REQUIRES_REASSESSMENT = "REQUIRES_REASSESSMENT"


N = NodeType
artifacts = {
    N.OBSERVATION,
    N.OBSERVATION_VERSION,
    N.QUALITY_ASSESSMENT,
    N.PROCESSING_OPERATION,
    N.ANALYSIS_RUN,
    N.ANALYSIS_RESULT,
    N.UNCERTAINTY_REPORT,
    N.EXPERIMENTAL_OUTCOME,
    N.EVIDENCE,
}
knowledge = {N.HYPOTHESIS_VERSION, N.CLAIM_VERSION}
scope = {N.PARTICIPANT, N.SESSION, N.COHORT, N.DATASET}
ONTOLOGY = {
    Relation.DERIVED_FROM: (artifacts, artifacts | {N.SOURCE_FILE}, "Source used to derive the origin node"),
    Relation.GENERATED_BY: (
        {N.ANALYSIS_RESULT, N.OBSERVATION_VERSION, N.UNCERTAINTY_REPORT, N.QUALITY_ASSESSMENT},
        {N.ANALYSIS_RUN, N.PROCESSING_OPERATION},
        "Producer of the origin node",
    ),
    Relation.OBSERVED_IN: (artifacts, {N.PARTICIPANT, N.SESSION}, "Recording scope"),
    Relation.PART_OF: (
        set(N),
        {N.DATASET, N.COHORT, N.PARTICIPANT, N.SESSION, N.HYPOTHESIS, N.CLAIM, N.EVIDENCE_COLLECTION},
        "Membership",
    ),
    Relation.USES_CONFIGURATION: (
        {
            N.ANALYSIS_RUN,
            N.PROCESSING_OPERATION,
            N.OBSERVATION_VERSION,
            N.INTERVENTION,
            N.NEGATIVE_CONTROL,
            N.SIMULATION_EVENT,
        },
        {N.PROCESSING_OPERATION},
        "Recorded configuration",
    ),
    Relation.HAS_SOURCE: (
        {N.OBSERVATION, N.OBSERVATION_VERSION, N.SOURCE_FILE},
        {N.SOURCE_FILE, N.DATASET},
        "Original source reference",
    ),
    Relation.DEPENDS_ON: (artifacts | knowledge, artifacts | {N.SOURCE_FILE}, "Required upstream input"),
    **{
        r: ({N.EVIDENCE, N.CLAIM_VERSION}, knowledge, "Scientific interpretation of evidence")
        for r in (Relation.SUPPORTS, Relation.CONTRADICTS, Relation.QUALIFIES)
    },
    Relation.ABOUT: (knowledge, scope, "Scientific scope"),
    Relation.RESPONDED_TO: (
        {N.EXPERIMENTAL_OUTCOME, N.OBSERVATION_VERSION},
        {N.INTERVENTION, N.NEGATIVE_CONTROL},
        "Outcome associated with an intervention",
    ),
    Relation.INTERVENED_ON: ({N.INTERVENTION, N.NEGATIVE_CONTROL}, scope, "Intervention target"),
    Relation.REVISES: (
        {N.HYPOTHESIS_VERSION, N.CLAIM_VERSION, N.EVIDENCE, N.OBSERVATION_VERSION},
        {N.HYPOTHESIS_VERSION, N.CLAIM_VERSION, N.EVIDENCE, N.OBSERVATION_VERSION},
        "New version revises prior",
    ),
    Relation.SUPERSEDES: (
        {N.HYPOTHESIS_VERSION, N.CLAIM_VERSION, N.EVIDENCE, N.OBSERVATION_VERSION},
        {N.HYPOTHESIS_VERSION, N.CLAIM_VERSION, N.EVIDENCE, N.OBSERVATION_VERSION},
        "New version replaces prior",
    ),
    Relation.INVALIDATES: (
        {N.OBSERVATION_VERSION, N.EVIDENCE, N.PROCESSING_OPERATION},
        artifacts,
        "Correction invalidates output",
    ),
    Relation.REQUIRES_REASSESSMENT: (
        {N.OBSERVATION_VERSION, N.EVIDENCE, N.PROCESSING_OPERATION},
        knowledge,
        "Correction requires scientific review",
    ),
}
Actor = Literal["HUMAN", "SYSTEM", "FUTURE_AGENT"]
HypStatus = Literal[
    "DRAFT",
    "OPEN",
    "UNDER_REVIEW",
    "SUPPORTED",
    "CONTRADICTED",
    "INCONCLUSIVE",
    "REQUIRES_REASSESSMENT",
    "SUPERSEDED",
    "ARCHIVED",
]
ClaimType = Literal[
    "DESCRIPTIVE",
    "ASSOCIATIONAL",
    "MODEL_DERIVED",
    "PREDICTIVE",
    "INTERVENTION_OBSERVATION",
    "CAUSAL_INTERPRETATION",
]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class KnowledgeInput(Strict):
    text: str = Field(min_length=1, max_length=5000)
    label: str = Field(min_length=1, max_length=200)
    domain: str | None = None
    hypothesis_type: str | None = None
    claim_type: ClaimType = "DESCRIPTIVE"
    participant_ids: list[str] = Field(default_factory=list)
    cohort_id: str | None = None
    regions: list[str] = Field(default_factory=list)
    modality: str | None = None
    temporal_scope: str | None = None
    population_scope: str | None = None
    analysis_run_id: str | None = None
    method_reference: str | None = None
    uncertainty_reference: str | None = None
    predicted_relationship: str | None = None
    predicted_direction: str | None = None
    predicted_outcome: str | None = None
    assumptions: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    falsification_conditions: list[str] = Field(default_factory=list)
    actor: Actor = "HUMAN"


class Revision(Strict):
    content: KnowledgeInput
    expected_version: str
    reason: str = Field(min_length=1, max_length=2000)
    trigger_evidence: list[str] = Field(default_factory=list)


class EvidenceInput(Strict):
    source_node_id: str
    additional_source_node_ids: list[str] = Field(default_factory=list)
    description: str = Field(min_length=1, max_length=2000)
    evidence_type: Literal["DIRECT", "DERIVED", "QUALITY", "EXPERIMENTAL"]
    population_scope: str | None = None
    temporal_scope: str | None = None
    spatial_scope: list[str] = Field(default_factory=list)
    actor: Actor = "HUMAN"
    supersedes: str | None = None
    reason: str | None = None
    validity: Literal["VALID", "QUALITY_LIMITED", "WITHDRAWN"] = "VALID"


class CollectionInput(Strict):
    label: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=2000)
    evidence_ids: list[str] = Field(default_factory=list)
    actor: Actor = "HUMAN"


class EdgeInput(Strict):
    source: str
    target: str
    relation: Relation
    reason: str = Field(min_length=1, max_length=2000)
    actor: Actor = "HUMAN"


class Reason(Strict):
    reason: str = Field(min_length=1, max_length=2000)
    actor: Actor = "HUMAN"


class StatusChange(Reason):
    status: HypStatus
    expected_version: str


class Correction(Reason):
    node_id: str
    correction: str = Field(min_length=1, max_length=2000)


class ExecuteCorrection(Correction):
    preview_token: str


class KnowledgeValidation:
    @staticmethod
    def check(content, kind):
        if (
            kind == N.CLAIM
            and content.claim_type == "CAUSAL_INTERPRETATION"
            and (not content.assumptions or not content.limitations)
        ):
            raise ValueError("Causal interpretations require assumptions and limitations")
        if content.population_scope == "COHORT" and not content.cohort_id:
            raise ValueError("Cohort scope requires an explicit cohort")
