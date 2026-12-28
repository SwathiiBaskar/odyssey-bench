"""Typed contracts shared by the investigator and runtime."""

from typing import Literal, Any
from pydantic import BaseModel, ConfigDict, Field

VERSION = "1.0.0"
MODALITIES = Literal["fMRI", "EEG"]
Output = Literal["signal", "functional", "effective", "latent", "longitudinal"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Objective(Strict):
    title: str = Field(min_length=3, max_length=200)
    scientific_question: str = Field(min_length=5, max_length=2000)
    description: str = Field(default="", max_length=2000)
    target_dataset_ids: list[str] = Field(default_factory=list)
    target_cohort_ids: list[str] = Field(default_factory=list)
    target_participant_ids: list[str] = Field(default_factory=list)
    target_session_ids: list[str] = Field(default_factory=list)
    target_observation_ids: list[str] = Field(default_factory=list)
    allowed_modalities: list[MODALITIES] = Field(default_factory=lambda: ["fMRI", "EEG"])
    analysis_preferences: list[Output] = Field(default_factory=lambda: ["functional"])
    desired_outputs: list[Output] = Field(default_factory=lambda: ["functional"])
    temporal_scope: Literal["full_recording"] | None = None
    spatial_scope: list[str] = Field(default_factory=list)
    investigation_constraints: list[str] = Field(default_factory=list)
    tool_budget: int = Field(default=100, ge=1, le=1000)
    analysis_budget: int = Field(default=8, ge=0, le=100)
    maximum_steps: int = Field(default=100, ge=1, le=1000)
    maximum_runtime: int = Field(default=600, ge=5, le=7200)
    investigation_seed: int = Field(default=42, ge=0, le=2**32 - 1)
    origin: Literal["user", "reference_scenario"] = "user"


class ToolResult(Strict):
    status: Literal[
        "SUCCESS",
        "SUCCESS_WITH_WARNINGS",
        "PARTIAL",
        "NOT_AVAILABLE",
        "NOT_ESTIMABLE",
        "INVALID_INPUT",
        "RESOURCE_LIMIT",
        "TIMEOUT",
        "RETRYABLE_FAILURE",
        "NON_RETRYABLE_FAILURE",
    ]
    data: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None
    provenance: list[str] = Field(default_factory=list)


class InvestigationTask(Strict):
    task_id: str
    investigation_id: str
    task_type: str
    title: str
    target: dict[str, str] = Field(default_factory=dict)
    required_tools: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    status: Literal["PENDING", "RUNNING", "COMPLETED", "SKIPPED", "FAILED"] = "PENDING"
    priority: int = 0
    execution_order: int
    attempts: int = 0
    result_references: list[str] = Field(default_factory=list)
    failure_information: str | None = None
    decision_rationale: str


class Finding(Strict):
    finding_id: str
    statement: str
    observation_id: str
    participant_id: str | None = None
    session_id: str | None = None
    dataset_id: str | None = None
    analysis_run_id: str
    evidence_id: str | None = None
    provenance_node_id: str | None = None
    origin: str
    modality: str
    task: str | None = None
    method: str | None = None
    estimation_status: str
    quality_warnings: list[str] = Field(default_factory=list)
    uncertainty: dict[str, Any] = Field(default_factory=dict)
    values: dict[str, Any] = Field(default_factory=dict)


class ResearchReport(Strict):
    report_id: str
    investigation_id: str
    version: int = 1
    created_at: str
    objective: Objective
    status: str
    population: list[dict[str, Any]]
    data_sources: list[dict[str, Any]]
    quality_findings: list[dict[str, Any]]
    analyses: list[dict[str, Any]]
    findings: list[Finding]
    uncertainty: list[str]
    limitations: list[str]
    evidence_references: list[str]
    provenance_references: list[str]
    unresolved_questions: list[str]
    decision_references: list[str]
    plan_versions: list[int]
    budgets: dict[str, Any]
    termination_reason: str
    policy_version: str
    reproducibility: dict[str, Any]
    reasoning: dict[str, Any] = Field(default_factory=dict)
    checksum: str
