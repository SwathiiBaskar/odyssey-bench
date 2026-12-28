from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator


class AnalysisConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    functional: Literal["auto", "pearson", "spearman", "partial", "imag_coherence", "none"] = "auto"
    detrend: bool = True
    standardize: bool = False
    task_regression: bool = True
    motion_regression: bool = True
    bold_high_pass: float | None = Field(default=None, gt=0)
    bold_low_pass: float | None = Field(default=None, gt=0)
    eeg_high_pass: float | None = Field(default=1, gt=0)
    eeg_low_pass: float | None = Field(default=45, gt=0)
    eeg_notch: float | None = Field(default=None, gt=0)
    eeg_reference: Literal["source", "average"] = "source"
    eeg_resample: float | None = Field(default=None, gt=0)
    band_low: float = Field(default=8, gt=0)
    band_high: float = Field(default=13, gt=0)
    spectral_seconds: float = Field(default=2, ge=1, le=10)
    window_seconds: float | None = Field(default=None, gt=0)
    overlap: float = Field(default=0.5, ge=0, lt=1)
    bootstrap: int = Field(default=40, ge=0, le=200)
    block_size: int = Field(default=8, ge=2, le=200)
    seed: int = Field(default=42, ge=0, le=2**32-1)
    effective: bool = True
    max_lag: int = Field(default=2, ge=1, le=4)
    ridge: float = Field(default=1, gt=0)
    latent: bool = True
    assumed_transition: float = Field(default=0.8, ge=0, lt=1)
    process_variance: float = Field(default=0.05, gt=0)
    measurement_variance: float = Field(default=0.05, gt=0)

    @model_validator(mode="after")
    def ordered(self):
        for low, high in ((self.bold_high_pass, self.bold_low_pass),
                          (self.eeg_high_pass, self.eeg_low_pass),
                          (self.band_low, self.band_high)):
            if low is not None and high is not None and low >= high:
                raise ValueError("Lower frequency must be below upper frequency")
        return self


class AnalysisRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    observation_id: str
    config: AnalysisConfig = Field(default_factory=AnalysisConfig)


class CompareRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    other_run_id: str
    kind: Literal["functional", "effective", "signals"] = "functional"
