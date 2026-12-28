"""Validated contracts for active synthetic experiments."""

from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class BudgetConfig(Strict):
    experiment: float = Field(default=30, ge=0)
    acquisition: float = Field(default=20, ge=0)
    processing: float = Field(default=20, ge=0)
    storage: float = Field(default=20, ge=0)
    tools: float = Field(default=20, ge=0)
    maximum_experiments: int = Field(default=3, ge=1, le=100)
    minimum_discrimination: float = Field(default=0.05, ge=0, le=1)


class CandidateRequest(Strict):
    hypothesis_set_id: str
    world_id: str | None = None
    budget: BudgetConfig = Field(default_factory=BudgetConfig)
    include_intervention: bool = True
    include_acquisition: bool = True


class ReserveRequest(Strict):
    idempotency_key: str = Field(min_length=8, max_length=128)


class ExecuteRequest(Strict):
    idempotency_key: str = Field(min_length=8, max_length=128)


class AdvanceRequest(Strict):
    expected_round: int | None = Field(default=None, ge=1)


ExperimentType = Literal["SIMULATED_ACQUISITION", "MATCHED_INTERVENTION", "REPROCESS_EXISTING"]
