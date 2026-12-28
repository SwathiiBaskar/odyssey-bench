"""Versioned contracts for qualitative scientific reasoning."""

from typing import Literal
from pydantic import BaseModel, ConfigDict, Field

POLICY = "scientific-reasoning/1.0"
BAD = {"STALE", "INVALIDATED", "SUPERSEDED", "WITHDRAWN", "REQUIRES_REASSESSMENT"}
Relationship = Literal[
    "STRONGLY_SUPPORTS",
    "SUPPORTS",
    "WEAKLY_SUPPORTS",
    "NEUTRAL",
    "WEAKLY_CONTRADICTS",
    "CONTRADICTS",
    "STRONGLY_CONTRADICTS",
    "QUALIFIES",
    "IRRELEVANT",
    "INDETERMINATE",
]
PredictionStatus = Literal["CONFIRMED", "CONTRADICTED", "PARTIALLY_SUPPORTED", "UNOBSERVED", "NOT_TESTABLE"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class ReasoningPolicy(Strict):
    version: Literal["scientific-reasoning/1.0"] = POLICY
    minimum_valid_fraction: float = Field(default=0.8, ge=0, le=1)
    minimum_samples: int = Field(default=20, ge=2)


class Prediction(Strict):
    prediction_id: str
    hypothesis_id: str
    hypothesis_version_id: str
    variable: str
    direction: str
    observation_ids: list[str]
    modality: str
    expected_observation: str
    falsification_condition: str
    assumption: str
    status: PredictionStatus
    evidence_ids: list[str] = Field(default_factory=list)
    actual: list[dict] = Field(default_factory=list)


class Assessment(Strict):
    assessment_id: str
    hypothesis_id: str
    hypothesis_version_id: str
    evidence_id: str
    evidence_version: str
    relationship: Relationship
    relevance: str
    scope_compatibility: str
    measurement_quality: dict
    statistical_support: dict
    model_adequacy: str
    dependence: dict
    limitations: list[str]
    explanation: str
    policy_version: str = POLICY


class GenerateRequest(Strict):
    investigation_id: str


class RevisionRequest(Strict):
    expected_version: str
    reason: str = Field(min_length=5, max_length=2000)
    operation: Literal[
        "NARROW_SCOPE",
        "MODIFY_PREDICTION",
        "ADD_ASSUMPTION",
        "REMOVE_UNSUPPORTED_ASSUMPTION",
        "RETAIN_HYPOTHESIS",
        "MARK_INCONCLUSIVE",
    ]
    observation_ids: list[str] = Field(default_factory=list)


class CompareRequest(Strict):
    set_id: str
    hypothesis_ids: list[str] = Field(default_factory=list)


class SetRequest(Strict):
    set_id: str


class BayesianRequest(Strict):
    set_id: str
    hypothesis_id: str
    evidence_id: str
    likelihood_model: Literal["normal_bootstrap_approximation"]
    prior_mean: float = Field(ge=-1, le=1)
    prior_sd: float = Field(ge=0.000001, le=10)
    sensitivity_prior_sd: float = Field(ge=0.000001, le=10)
    assumptions_acknowledged: Literal[True]


class EvaluateRequest(Strict):
    set_id: str
    hypothesis_id: str
    evidence_id: str
