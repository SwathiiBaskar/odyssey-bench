"""Contracts for the opt-in longitudinal simulator."""

from typing import Literal
from pydantic import BaseModel, ConfigDict, Field
from .models import WorldConfig


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Budgets(StrictModel):
    acquisition: float = Field(default=1000, ge=0)
    processing: float = Field(default=1000, ge=0)
    storage: float = Field(default=1000, ge=0)
    observations: float = Field(default=1000, ge=0)
    experiments: float = Field(default=100, ge=0)
    tools: float = Field(default=100, ge=0)


class LongConfig(WorldConfig):
    participant_variation: float = Field(default=0.15, ge=0, le=0.8)
    session_evolution: float = Field(default=0.015, ge=0, le=0.15)
    measurement_noise: float = Field(default=0.05, ge=0, le=2)
    drift_per_tick: float = Field(default=0.0002, ge=-0.02, le=0.02)
    dropout_probability: float = Field(default=0, ge=0, le=1)
    missingness: Literal["MCAR", "MAR", "MNAR"] = "MCAR"
    budgets: Budgets = Field(default_factory=Budgets)


class LongCreate(StrictModel):
    config: LongConfig = Field(default_factory=LongConfig)
    demo_schedule: bool = True
    initial_sessions: int = Field(default=1, ge=0, le=8)


class AcquisitionConfig(StrictModel):
    modality: Literal["fMRI", "EEG"]
    version: int = 1
    enabled: bool = True
    protocol: str = "simulated-v1"
    interval: int = 1
    spatial_resolution_mm: float = Field(default=3, gt=0)
    volume_dimensions: list[int] = Field(default_factory=lambda: [64, 64, 24])
    gain: float = Field(default=1, gt=0, le=20)
    offset: float = 0
    noise: float = Field(default=0.05, ge=0, le=10)
    drift: float = 0
    gain_drift: float = 0
    channels: list[str] = Field(default_factory=lambda: [f"E{i + 1:02}" for i in range(8)])
    dropped_channels: list[str] = Field(default_factory=list)
    channel_noise: dict[str, float] = Field(default_factory=dict)

    @property
    def sampling_frequency(self):
        return 1 / self.interval


EventType = Literal[
    "connectivity_change",
    "neural_input",
    "persistent_dynamics",
    "temporary_perturbation",
    "participant_change",
    "protocol_change",
    "tr_change",
    "resolution_change",
    "gain_change",
    "noise_change",
    "sensor_drift",
    "channel_dropout",
    "modality_change",
    "missing_session",
    "participant_dropout",
    "temporary_unavailable",
    "missing_modality",
    "partial_acquisition",
    "corrupted_observation",
    "truncated_recording",
    "missing_segment",
    "corrupted_metadata",
    "invalid_configuration",
    "channel_order_mismatch",
    "acquisition_exhausted",
    "storage_exhausted",
    "processing_exhausted",
    "tool_failure",
    "timeout",
    "partial_tool_result",
    "intervention",
    "negative_control",
]

CATEGORIES = {
    **dict.fromkeys(
        [
            "connectivity_change",
            "neural_input",
            "persistent_dynamics",
            "temporary_perturbation",
            "participant_change",
        ],
        "biological",
    ),
    **dict.fromkeys(
        [
            "protocol_change",
            "tr_change",
            "resolution_change",
            "gain_change",
            "noise_change",
            "sensor_drift",
            "channel_dropout",
            "modality_change",
        ],
        "acquisition",
    ),
    **dict.fromkeys(
        [
            "missing_session",
            "participant_dropout",
            "temporary_unavailable",
            "missing_modality",
            "partial_acquisition",
        ],
        "availability",
    ),
    **dict.fromkeys(
        [
            "corrupted_observation",
            "truncated_recording",
            "missing_segment",
            "corrupted_metadata",
            "invalid_configuration",
            "channel_order_mismatch",
        ],
        "integrity",
    ),
    **dict.fromkeys(["acquisition_exhausted", "storage_exhausted", "processing_exhausted"], "resource"),
    **dict.fromkeys(["tool_failure", "timeout", "partial_tool_result"], "tool"),
    "intervention": "intervention",
    "negative_control": "negative_control",
}


class EventParameters(StrictModel):
    modality: Literal["fMRI", "EEG", "both"] = "both"
    region_ids: list[str] = Field(default_factory=list)
    source_region_ids: list[str] = Field(default_factory=list)
    magnitude: float = Field(default=0.1, ge=-2, le=2)
    duration: int = Field(default=1, ge=1, le=16000)
    value: float = 0
    gain_drift: float = Field(default=0, ge=-0.001, le=0.001)
    channel_noise: dict[str, float] = Field(default_factory=dict)
    protocol: str = "updated"
    channels: list[str] = Field(default_factory=list)
    session_index: int | None = Field(default=None, ge=1, le=8)
    missingness_mechanism: Literal["MCAR", "MAR", "MNAR"] = "MCAR"
    reason: str = "Scenario event"
    recoverable: bool = True
    control: Literal["sham", "non_target", "zero"] = "sham"
    persistent: bool = False
    mechanism: Literal["input", "connectivity"] = "input"
    resource: Literal["acquisition", "processing", "storage", "observations", "experiments", "tools"] = (
        "tools"
    )


class EventRequest(StrictModel):
    event_type: EventType
    target_type: Literal["participant", "cohort"] = "participant"
    target_id: str
    timing: Literal["tick", "before_session", "after_session", "consequence"] = "tick"
    scheduled_time: int = Field(default=0, ge=0)
    session_index: int | None = Field(default=None, ge=1, le=8)
    depends_on: str | None = None
    delay: int = Field(default=0, ge=0)
    priority: int = Field(default=50, ge=0, le=100)
    parameters: EventParameters = Field(default_factory=EventParameters)
    require_available: bool = True


class AdvanceRequest(StrictModel):
    ticks: int | None = Field(default=None, ge=1, le=16000)


class InterventionRequest(StrictModel):
    target_id: str
    region_ids: list[str] = Field(min_length=1)
    source_region_ids: list[str] = Field(default_factory=list)
    control_region_ids: list[str] = Field(default_factory=list)
    onset: int = Field(ge=0)
    duration: int = Field(default=8, ge=1, le=16000)
    magnitude: float = Field(default=0.3, ge=-2, le=2)
    mechanism: Literal["input", "connectivity"] = "input"
    persistent: bool = False
    control: Literal["sham", "non_target", "zero"] = "sham"
