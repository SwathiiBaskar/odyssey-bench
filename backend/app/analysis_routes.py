import json
import sqlite3
import numpy as np
from fastapi import APIRouter, HTTPException, Query
from .analysis_models import AnalysisRequest, CompareRequest
from .analysis_inputs import InputUnavailable
from .analysis_service import AnalysisStore, run_analysis, clean, METHOD_VERSION
from .analysis_connectivity import network_metrics
from .analysis_signals import spectrum

router=APIRouter(prefix="/api/analysis")


def require(rid):
    store=AnalysisStore()
    doc=store.get(rid)
    if not doc:
        raise HTTPException(404,"Analysis run not found")
    return store,doc


@router.get("/capabilities")
def capabilities():
    store=AnalysisStore()
    observations=[]
    with store.connect() as db:
        for table in ("observations","sim_observations"):
            try:
                rows=db.execute(f"SELECT document FROM {table} ORDER BY id").fetchall()
            except sqlite3.OperationalError:
                continue
            for row in rows:
                m=json.loads(row[0])
                observations.append({k:m.get(k) for k in ("observation_id","participant_id","session_id",
                    "session_index","dataset_id","world_id","modality","origin","task","status")})
    return {"method_version":METHOD_VERSION,"observations":observations,
        "functional":{"fMRI":["pearson","spearman","partial"],"EEG":["imag_coherence"]},
        "effective":"ridge VAR on regional observations when adequate",
        "latent":"synthetic regional measurements with documented gain and offset only",
        "structural":"Real diffusion evidence unavailable. Synthetic truth is in simulator inspection."}


@router.post("/runs")
def create_run(request:AnalysisRequest):
    try:
        return run_analysis(request)
    except InputUnavailable as exc:
        raise HTTPException(422,str(exc)) from exc


@router.get("/runs")
def runs():
    return AnalysisStore().list()


@router.get("/runs/{rid}")
def run(rid:str):
    return require(rid)[1]


@router.get("/runs/{rid}/quality")
def quality(rid:str):
    return require(rid)[1].get("quality",{})


@router.get("/runs/{rid}/spectrum")
def spectral_result(rid:str,region:str):
    store,doc=require(rid)
    if doc["modality"]!="EEG" or doc["time_unit"]!="s" or region not in doc["node_ids"] or "processing" not in doc:
        raise HTTPException(422,"Select an EEG channel from a completed analysis")
    x=store.arrays(rid,"signals")["processed"][:,doc["node_ids"].index(region)]
    return clean(spectrum(x,doc["processing"]["sampling_frequency"]))


@router.get("/runs/{rid}/quality/timeline")
def quality_timeline(rid:str,start:int=Query(0,ge=0),stop:int|None=Query(None,ge=0)):
    store,doc=require(rid)
    arrays=store.arrays(rid,"quality")
    indices=arrays.get("sample_index")
    if indices is None:
        return {"status":"NOT_ESTIMABLE"}
    end=min(len(indices),start+2000) if stop is None else stop
    if start>=end or end>len(indices) or end-start>2000:
        raise HTTPException(422,"Invalid quality window")
    return clean({k:v[start:end] for k,v in arrays.items() if k!="regional_tsnr"})


@router.get("/runs/{rid}/provenance")
def provenance(rid:str):
    doc=require(rid)[1]
    return {k:doc.get(k) for k in ("analysis_run_id","input_observation_ids","input_checksums",
        "source_checksum","configuration","method_version","software","atlas_id","atlas_version",
        "artifacts","created_at","completed_at","status")}


@router.get("/runs/{rid}/signals")
def signals(rid:str,kind:str="processed",start:int=Query(0,ge=0),stop:int|None=Query(None,ge=0),
            columns:str|None=None):
    store,doc=require(rid)
    arrays=store.arrays(rid,"signals")
    if kind not in ("raw","processed","task_fit","residual") or kind not in arrays:
        raise HTTPException(404,"Signal derivative unavailable")
    x=arrays[kind]
    labels=doc["node_ids"]
    selected=columns.split(",") if columns else labels[:8]
    end=min(len(x),start+2000) if stop is None else stop
    if start>=end or end>len(x) or end-start>2000 or len(selected)>64 or len(set(selected))!=len(selected) or any(
            c not in labels for c in selected):
        raise HTTPException(422,"Invalid signal window or columns")
    idx=[labels.index(c) for c in selected]
    values=x[start:end,idx]
    return clean({"time":arrays["time"][start:end],"values":values,"valid":np.isfinite(values),
        "node_ids":selected,"time_unit":doc["time_unit"],"units":doc["processing"]["units"] if kind=="processed"
            else "source units","kind":kind,"task_events":doc["task_events"]})


@router.get("/runs/{rid}/latent-states")
def latent(rid:str,start:int=Query(0,ge=0),stop:int|None=Query(None,ge=0),region:str|None=None):
    store,doc=require(rid)
    a=store.arrays(rid,"latent")
    if not a:
        return {"status":"NOT_ESTIMABLE","model":doc.get("latent",{})}
    labels=doc["node_ids"]
    if region and region not in labels:
        raise HTTPException(422,"Unknown region")
    n=len(a["state"])
    end=min(n,start+2000) if stop is None else stop
    if start>=end or end>n or end-start>2000:
        raise HTTPException(422,"Invalid latent window")
    i=labels.index(region) if region else 0
    return clean({"status":doc["latent"]["status"],"model":doc["latent"],"region":labels[i],
        "state":a["state"][start:end,i],"variance":a["covariance"][start:end,i,i],
        "prediction_variance":a["prediction_covariance"][start:end,i,i],
        "residual":a["residual"][start:end,i],"time":np.arange(start,end),
        "time_unit":doc["time_unit"]})


@router.get("/runs/{rid}/connectivity")
def connectivity(rid:str):
    doc=require(rid)[1]
    return {k:doc.get(k,{}) for k in ("functional","structural","effective","windows","node_ids")}


@router.get("/runs/{rid}/connectivity/functional")
def functional_result(rid:str,window:int=Query(0,ge=0)):
    store,doc=require(rid)
    if window>=len(doc.get("windows",[])):
        return {"status":"NOT_ESTIMABLE","model":doc.get("functional",{})}
    a=store.arrays(rid,"functional")
    prefix=f"w{window}_"
    return clean({"kind":"functional","node_ids":doc["node_ids"],"model":doc["functional"],
        "window":doc["windows"][window],**{k[len(prefix):]:v for k,v in a.items() if k.startswith(prefix)}})


@router.get("/runs/{rid}/connectivity/structural")
def structural_result(rid:str):
    return require(rid)[1].get("structural",{})


@router.get("/runs/{rid}/connectivity/effective")
def effective_result(rid:str):
    store,doc=require(rid)
    return clean({"kind":"effective","node_ids":doc["node_ids"],"model":doc.get("effective",{}),
                  **store.arrays(rid,"effective")})


@router.get("/runs/{rid}/uncertainty")
def uncertainty(rid:str):
    return require(rid)[1].get("uncertainty",{})


@router.get("/runs/{rid}/network-metrics")
def metrics(rid:str,kind:str="functional",window:int=Query(0,ge=0)):
    store,doc=require(rid)
    if kind=="functional":
        a=store.arrays(rid,"functional").get(f"w{window}_weights")
    elif kind=="effective":
        a=store.arrays(rid,"effective").get("weights")
    else:
        raise HTTPException(422,"Choose functional or effective")
    if a is None:
        return {"status":"NOT_ESTIMABLE"}
    return {"kind":kind,"definition":"Finite edge count and signed weight sums; target rows for directed graphs.",
        "nodes":[{"id":doc["node_ids"][v["index"]],**v} for v in network_metrics(a,kind=="effective")]}


@router.get("/participants/{pid}/history")
def history(pid:str):
    return [d for d in AnalysisStore().list() if d["participant_id"]==pid]


@router.get("/sessions/{sid}/results")
def session_results(sid:str):
    return [d for d in AnalysisStore().list() if d.get("session_id")==sid]


@router.post("/runs/{rid}/compare")
def compare(rid:str,request:CompareRequest):
    store,a=require(rid)
    _,b=require(request.other_run_id)
    if a["modality"]!=b["modality"] or a["node_ids"]!=b["node_ids"] or a["time_unit"]!=b["time_unit"]:
        raise HTTPException(422,"Comparison requires matching modality, node order and time units")
    if request.kind=="signals":
        if a.get("processing",{}).get("units")!=b.get("processing",{}).get("units"):
            raise HTTPException(422,"Signal units differ")
        x=store.arrays(rid,"signals").get("processed")
        y=store.arrays(b["analysis_run_id"],"signals").get("processed")
        if x is None or y is None or x.shape!=y.shape or a["input_step"]!=b["input_step"]:
            raise HTTPException(422,"Signal comparison requires matching sample grids")
    else:
        if request.kind=="functional" and a.get("functional",{}).get("method")=="none":
            raise HTTPException(422,"Functional estimates are disabled")
        key="w0_weights" if request.kind=="functional" else "weights"
        x=store.arrays(rid,request.kind).get(key)
        y=store.arrays(b["analysis_run_id"],request.kind).get(key)
        if x is None or y is None:
            raise HTTPException(422,"Requested estimates are unavailable")
        if request.kind=="effective" and (a["input_step"]!=b["input_step"] or
                a.get("effective",{}).get("lag")!=b.get("effective",{}).get("lag")):
            raise HTTPException(422,"Effective temporal models differ")
    return clean({"left":rid,"right":request.other_run_id,"kind":request.kind,
        "difference":y-x,"node_ids":a["node_ids"],
        "methods":[a.get(request.kind,{}).get("method"),b.get(request.kind,{}).get("method")],
        "bands":[a.get(request.kind,{}).get("band_hz"),b.get(request.kind,{}).get("band_hz")],
        "note":"Right minus left. Missing values remain missing. Method or band changes affect interpretation."})
