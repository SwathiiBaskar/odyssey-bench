from enum import Enum
from pathlib import Path
from typing import Literal
from pydantic import BaseModel, Field

class Origin(str, Enum):
    REAL = "REAL_SOURCE"
    SYNTHETIC = "SYNTHETIC"
    DERIVED = "DERIVED"
    SIMULATED = "SIMULATED_OBSERVATION"

class Dataset(BaseModel):
    dataset_id: str
    dataset_name: str
    source_repository: str
    accession_id: str
    version: str
    doi: str | None = None
    licence: str
    citation: str
    modalities: list[str]
    participant_count: int | None = None
    session_count: int | None = None
    source_uri: str
    local_path: str | None = None
    dataset_origin: Origin = Origin.REAL
    ingestion_status: str = "catalogue_only"
    checksum: str | None = None
    metadata: dict = Field(default_factory=dict)

class Cohort(BaseModel):
    cohort_id: str
    cohort_name: str
    description: str
    cohort_type: Literal["real", "synthetic"]
    dataset_id: str | None = None
    participant_ids: list[str]
    provenance: dict = Field(default_factory=dict)

class Session(BaseModel):
    session_id: str
    participant_id: str
    session_number: int
    acquisition_date: str | None = None
    acquisition_protocol: str | None = None
    origin: Origin
    observations: list[str] = Field(default_factory=list)
    quality_status: str = "unassessed"

class Participant(BaseModel):
    participant_id: str
    source_participant_id: str
    cohort_id: str
    dataset_id: str | None = None
    origin: Origin
    sessions: list[Session] = Field(default_factory=list)
    modalities: list[str] = Field(default_factory=list)
    metadata: dict = Field(default_factory=dict)

class Region(BaseModel):
    region_id: str
    canonical_name: str
    hemisphere: Literal["L", "R"]
    network: str
    parent_region_id: str
    atlas_id: str = "Schaefer2018-100-7"
    atlas_version: str = "2018"
    coordinates: tuple[float, float, float] | None = None
    coordinate_space: str | None = None
    provenance: str

class Observation(BaseModel):
    observation_id: str
    participant_id: str
    session_id: str
    modality: str
    origin: Origin
    source_uri: str | None = None
    dataset_version: str | None = None
    licence: str | None = None
    acquisition: dict = Field(default_factory=dict)
    processing_history: list[dict] = Field(default_factory=list)
    checksum: str | None = None

class WorldConfig(BaseModel):
    seed: int = Field(default=42, ge=0, le=2**32-1)
    participants: int = Field(default=4, ge=1, le=20)
    sessions: int = Field(default=3, ge=1, le=8)
    regions: int = Field(default=16, ge=4, le=20)
    time_steps: int = Field(default=160, ge=16, le=2000)
    structural_density: float = Field(default=0.25, ge=0.05, le=0.8)
    process_noise: float = Field(default=0.12, ge=0.01, le=1.0)

class WorldRequest(BaseModel):
    config: WorldConfig = Field(default_factory=WorldConfig)

def resolved_data_dir() -> Path:
    import os
    return Path(os.environ.get("NEURAL_DATA_DIR", Path(__file__).resolve().parents[2] / "data")).resolve()

