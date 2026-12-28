"""Observation contracts, persistence and bounded access to file-backed arrays."""
import hashlib
import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol
import numpy as np
from pydantic import BaseModel, Field
from .storage import Store
from .fetch_demo import digest

SCHEMA = "2.0.0"

class ProcessingConfig(BaseModel):
    registration: str = Field(default="raw_affine", pattern="^raw_affine$")
    detrend: bool = False
    standardize: bool = False
    smoothing_fwhm: float | None = Field(default=None, gt=0, le=15)
    high_pass: float | None = Field(default=None, gt=0, le=0.5)
    low_pass: float | None = Field(default=None, gt=0, le=0.5)
    motion_regression: bool = False
    fd_threshold: float | None = Field(default=0.5, gt=0, le=10)

class ObservationArtifact(BaseModel):
    observation_id: str
    artifact_version: str = SCHEMA
    dataset_id: str
    cohort_id: str
    participant_id: str
    session_id: str
    acquisition_id: str
    modality: str
    origin: str = "DERIVED"
    source_origin: str = "REAL_SOURCE"
    task: str | None = None
    run: str | None = None
    source_files: list[dict]
    acquisition_metadata: dict
    spatial_reference: str
    atlas_id: str | None = None
    atlas_version: str | None = None
    region_ids: list[str] = Field(default_factory=list)
    channel_ids: list[str] = Field(default_factory=list)
    sampling_frequency: float | None = None
    repetition_time: float | None = None
    data_shape: list[int]
    axis_names: list[str]
    data_units: str
    processing_configuration: dict
    preprocessing_status: str
    processing_status: str = "complete"
    quality_metrics: dict
    missingness_summary: dict
    uncertainty_descriptors: dict
    provenance: dict
    storage_location: str
    checksum: str
    created_at: str

class AcquisitionProvider(Protocol):
    def inspect(self, path: Path, **kwargs) -> dict: ...
    def process(self, acquisition: dict, config: ProcessingConfig, out: Path) -> ObservationArtifact: ...

def identifier(prefix, value):
    return prefix+"-"+hashlib.sha256(json.dumps(value,sort_keys=True).encode()).hexdigest()[:20]

def now():
    return datetime.now(timezone.utc).isoformat()

class ObservationStore(Store):
    def __init__(self, root=None):
        super().__init__(root)
        self.artifacts = self.root/"observations"
        self.artifacts.mkdir(exist_ok=True)
        with self.connect() as c:
            c.executescript("""
            CREATE TABLE IF NOT EXISTS acquisitions (id TEXT PRIMARY KEY, document TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS observations (id TEXT PRIMARY KEY, document TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS acquisition_jobs
                (id TEXT PRIMARY KEY, document TEXT NOT NULL);
            """)

    def put(self, table, key, doc):
        if table not in {"acquisitions","observations","acquisition_jobs"}:
            raise ValueError("Unknown table")
        with self.connect() as c:
            c.execute(f"INSERT OR REPLACE INTO {table} VALUES (?,?)",(key,json.dumps(doc,allow_nan=False)))

    def get(self, table, key):
        if table not in {"acquisitions","observations","acquisition_jobs"}:
            raise ValueError("Unknown table")
        with self.connect() as c:
            row=c.execute(f"SELECT document FROM {table} WHERE id=?",(key,)).fetchone()
        return json.loads(row[0]) if row else None

    def list(self, table):
        if table not in {"acquisitions","observations","acquisition_jobs"}:
            raise ValueError("Unknown table")
        with self.connect() as c:
            rows=c.execute(f"SELECT document FROM {table} ORDER BY id").fetchall()
        return [json.loads(r[0]) for r in rows]

    def window(self, artifact, start, stop, columns, stride):
        folder=self.artifacts/artifact["observation_id"]
        values=np.load(folder/"signal.npy",mmap_mode="r")
        times=np.load(folder/"time.npy",mmap_mode="r")
        status=np.load(folder/"frame_status.npy",mmap_mode="r")
        valid=np.load(folder/"valid.npy",mmap_mode="r")
        indices=np.arange(start,stop,stride)
        selected=np.asarray(values[np.ix_(indices,columns)])
        mask=np.asarray(valid[np.ix_(indices,columns)],dtype=bool)
        return {"indices":indices.tolist(),"time":times[indices].tolist(),
            "frame_status":status[indices].tolist(),"valid":mask.tolist(),
            "values":[[float(v) if ok and np.isfinite(v) else None for v,ok in zip(row,m)]
                      for row,m in zip(selected,mask)],
            "columns":columns,"units":artifact["data_units"],"axis_names":["time","region" if artifact["modality"]=="fMRI" else "channel"]}

def artifact_files(out: Path):
    return {p.name:digest(p) for p in sorted(out.iterdir()) if p.is_file()}

def save_arrays(out, signal, times, status, valid):
    np.save(out/"signal.npy",np.asarray(signal,dtype=np.float32),allow_pickle=False)
    np.save(out/"time.npy",np.asarray(times,dtype=np.float64),allow_pickle=False)
    np.save(out/"frame_status.npy",np.asarray(status,dtype="U24"),allow_pickle=False)
    np.save(out/"valid.npy",np.asarray(valid,dtype=bool),allow_pickle=False)

def parse_entities(name):
    return dict(token.split("-",1) for token in name.split(".")[0].split("_") if "-" in token)

def clean_id(value):
    if not re.fullmatch(r"[A-Za-z0-9_-]+",value):
        raise ValueError("Invalid identifier")
    return value

def new_job(store, kind, target):
    job={"job_id":"job-"+uuid.uuid4().hex,"kind":kind,"target":target,"status":"queued","created_at":now()}
    store.put("acquisition_jobs",job["job_id"],job)
    return job
