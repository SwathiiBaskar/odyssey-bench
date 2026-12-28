from typing import Literal
from pydantic import BaseModel, ConfigDict, Field

Family = Literal[
    "clean_baseline",
    "biological_change",
    "acquisition_confound",
    "combined_change",
    "noise_missingness",
    "participant_dropout",
    "corrupted_observation",
    "intervention_control",
    "ambiguous",
    "resource_constrained",
    "runtime_failure",
    "evidence_dependence",
]
Split = Literal["development", "validation", "held_out"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class ScenarioRequest(Strict):
    family: Family
    seed: int = Field(ge=0, le=2**32 - 1)
    difficulty: Literal["easy", "moderate", "hard"] = "moderate"
    split: Split = "development"


class BenchmarkRequest(Strict):
    families: list[Family] = Field(min_length=1)
    seed: int = Field(ge=0, le=2**32 - 1)
    trials_per_family: int = Field(default=1, ge=1, le=20)
    difficulty: Literal["easy", "moderate", "hard"] = "moderate"
    split: Split = "development"
    agent_ids: list[str] = Field(default_factory=lambda: ["reference-investigator"])


class EvaluateRequest(Strict):
    agent_id: str = "reference-investigator"
    agent_version: str = "1.0.0"
    benchmark_run_id: str | None = None


class ReplayRequest(Strict):
    mode: Literal["environment", "investigation"] = "environment"
