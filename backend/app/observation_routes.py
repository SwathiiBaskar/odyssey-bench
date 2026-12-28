from typing import Literal
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from .observations import ObservationStore, ProcessingConfig
from .observation_jobs import enqueue, process
from .registry import list_datasets
import numpy as np
import json
from .fetch_demo import digest

router=APIRouter(prefix="/api")

class DownloadRequest(BaseModel):
    dataset_id: Literal["ds002422"]="ds002422"
    version: Literal["1.1.0"]="1.1.0"
    participant: str=Field(default="sub-01",pattern=r"^sub-[A-Za-z0-9]+$")
    task: str=Field(default="arithm",pattern=r"^[A-Za-z0-9]+$")
    run: str | None=Field(default="01",pattern=r"^[A-Za-z0-9]+$")
    session: str | None=Field(default=None,pattern=r"^[A-Za-z0-9]+$")
    modality: Literal["BOLD","T1w"]="BOLD"

def require(store, table, key):
    doc=store.get(table,key)
    if doc is None:
        raise HTTPException(404,"Record not found")
    return doc

@router.get("/acquisitions/sources")
def sources():
    return [d.model_dump(mode="json") for d in list_datasets()]

@router.get("/acquisitions")
def acquisitions(modality: str | None=None):
    return [a for a in ObservationStore().list("acquisitions") if not modality or a["modality"]==modality]

@router.get("/fmri/runs")
def fmri_runs():
    return acquisitions("fMRI")

@router.get("/eeg/recordings")
def eeg_recordings():
    return acquisitions("EEG")

@router.get("/acquisitions/{acquisition_id}")
def acquisition(acquisition_id: str):
    return require(ObservationStore(),"acquisitions",acquisition_id)

@router.get("/acquisitions/{acquisition_id}/status")
def acquisition_status(acquisition_id: str):
    store=ObservationStore()
    require(store,"acquisitions",acquisition_id)
    return [j for j in store.list("acquisition_jobs") if j["target"]==acquisition_id]

@router.post("/acquisitions/{acquisition_id}/process",status_code=202)
def process_acquisition(acquisition_id: str, config: ProcessingConfig):
    store=ObservationStore()
    acq=require(store,"acquisitions",acquisition_id)
    return enqueue(store,"process",acquisition_id,lambda:process(store,acq,config))

@router.post("/downloads",status_code=202)
def download(request: DownloadRequest):
    store=ObservationStore()
    def run():
        from .fetch_demo import fetch
        from .bids import inspect_bids
        from .fmri import discover
        root,_=fetch(store.root,request.participant,request.task,request.run,request.session,request.modality)
        store.save_import(*inspect_bids(root,request.dataset_id,request.version))
        acqs=discover(root,request.dataset_id,request.version,store)
        return {"acquisition_ids":[a["acquisition_id"] for a in acqs]}
    return enqueue(store,"download",request.model_dump_json(),run)

@router.get("/downloads/manifest")
def download_manifest():
    store=ObservationStore()
    source=store.root/"sources"/"ds002422"/"1.1.0"
    manifest=store.root/"demo-source-manifest.json"
    entries=json.loads(manifest.read_text(encoding="utf-8"))["source_files"] if manifest.exists() else []
    result=[]
    for entry in entries:
        path=source/entry["path"]
        status="missing" if not path.exists() else "verified" if digest(path)==entry["sha256"] else "changed"
        result.append({**entry,"status":status})
    for partial in source.rglob("*.partial"):
        result.append({"path":partial.relative_to(source).as_posix().removesuffix(".partial"),
                       "status":"partial","bytes_downloaded":partial.stat().st_size})
    return {"dataset_id":"ds002422","version":"1.1.0","files":result}

@router.get("/jobs/{job_id}")
def job_status(job_id: str):
    return require(ObservationStore(),"acquisition_jobs",job_id)

@router.get("/observations")
def observations(modality: str | None=None):
    return [o for o in ObservationStore().list("observations") if not modality or o["modality"]==modality]

@router.get("/observations/{observation_id}")
def observation(observation_id: str):
    return require(ObservationStore(),"observations",observation_id)

@router.get("/observations/{observation_id}/metadata")
def metadata(observation_id: str):
    return observation(observation_id)

@router.get("/observations/{observation_id}/quality")
def quality(observation_id: str):
    store=ObservationStore()
    if observation_id.startswith("sim-"):
        from .long_store import LongStore
        sim=LongStore(store.root).get_doc("sim_observations",observation_id)
        if not sim:
            raise HTTPException(404,"Observation not found")
        return sim.get("quality",{"status":sim["status"]})
    obs=require(store,"observations",observation_id)
    result=dict(obs["quality_metrics"])
    fd_path=store.artifacts/observation_id/"fd.npy"
    if fd_path.exists():
        fd=np.load(fd_path,mmap_mode="r")
        if np.isfinite(fd).any():
            step=max(1,int(np.ceil(len(fd)/2000)))
            result["fd_trace"]=[float(x) if np.isfinite(x) else None for x in fd[::step]]
            result["fd_stride"]=step
    return result

@router.get("/observations/{observation_id}/uncertainty")
def uncertainty(observation_id: str):
    return observation(observation_id)["uncertainty_descriptors"]

@router.get("/observations/{observation_id}/provenance")
def provenance(observation_id: str):
    return observation(observation_id)["provenance"]

@router.get("/observations/{observation_id}/coverage")
def coverage(observation_id: str):
    obs=observation(observation_id)
    return {"region_ids":obs["region_ids"],"channel_ids":obs["channel_ids"],
            "regions":obs["quality_metrics"].get("regions",[]),
            "channels":obs["quality_metrics"].get("channels",[])}

@router.get("/observations/{observation_id}/missingness")
def missingness(observation_id: str):
    return observation(observation_id)["missingness_summary"]

@router.get("/observations/{observation_id}/confounds")
def confounds(observation_id: str):
    obs=observation(observation_id)
    return {"configuration":obs["processing_configuration"],
            "selected":obs["provenance"].get("selected_confounds",[]),
            "rejected":obs["provenance"].get("rejected_confounds",{})}

@router.get("/observations/{observation_id}/timeseries")
def timeseries(observation_id: str, columns: str | None=None, start: int=Query(0,ge=0),
               stop: int | None=Query(None,ge=0), stride: int=Query(1,ge=1)):
    store=ObservationStore()
    obs=require(store,"observations",observation_id)
    labels=obs["region_ids"] if obs["modality"]=="fMRI" else obs["channel_ids"]
    selected=columns.split(",") if columns else labels[:8]
    if not selected or len(selected)>64 or len(set(selected))!=len(selected) or any(x not in labels for x in selected):
        raise HTTPException(422,"Select up to 64 distinct known columns")
    n=obs["data_shape"][0]
    end=min(n,start+2000*stride) if stop is None else stop
    if start>=n or end>n or end<=start or (end-start+stride-1)//stride>2000:
        raise HTTPException(422,"Invalid window or more than 2000 samples")
    return {**store.window(obs,start,end,[labels.index(x) for x in selected],stride),"column_ids":selected}
