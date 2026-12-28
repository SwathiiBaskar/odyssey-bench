import numpy as np
import pytest
from fastapi.testclient import TestClient
from threadpoolctl import threadpool_limits

from app.analysis_connectivity import (bh_fdr, correlation, imaginary_coherence, functional,
                                       effective, network_metrics)
from app.analysis_latent import kalman_smooth, reconstruct
from app.analysis_models import AnalysisConfig, AnalysisRequest
from app.analysis_signals import bold_process, quality, frame_quality, task_design
from app.analysis_inputs import load_input, InputUnavailable
from app.analysis_service import AnalysisStore, run_analysis
from app.long_models import LongConfig, LongCreate
from app.long_store import LongStore
from app.main import app


def test_correlations_missingness_and_signs():
    t=np.linspace(-2,2,100)
    x=np.column_stack([t,-t,t*0,np.full(100,np.nan)])
    x[20:30,0]=np.nan
    for method in ("pearson","spearman"):
        w,c=correlation(x,method)
        assert w[0,1]==pytest.approx(-1)
        assert c[0,1]==90 and np.isnan(w[2:,:]).all()
        assert np.isnan(np.diag(w)).all()
    assert network_metrics(w)[3]["degree"] is None


def test_partial_and_fdr():
    rng=np.random.default_rng(4)
    x=rng.normal(size=(500,3))
    x[:,1]+=2*x[:,0]
    w,_=correlation(x,"partial")
    assert w[0,1]>.7 and np.allclose(w,w.T,equal_nan=True)
    assert np.allclose(bh_fdr([.01,.04,.03]),[.03,.04,.04])
    with pytest.raises(ValueError):
        bh_fdr([1.2])


def test_imaginary_coherence_rejects_zero_lag():
    t=np.arange(1600)/160
    x=np.column_stack([np.sin(2*np.pi*10*t),np.cos(2*np.pi*10*t),np.sin(2*np.pi*10*t)])
    w,c,_=imaginary_coherence(x,160,8,13,2)
    assert w[0,1]>.7 and w[0,2]<1e-8
    assert c[0,1]==5


def test_bootstrap_is_reproducible_and_windows_are_bounded():
    x=np.random.default_rng(1).normal(size=(100,4))
    cfg=AnalysisConfig(bootstrap=12,window_seconds=50)
    a,_=functional(x,cfg,"fMRI",1,"s")
    b,_=functional(x,cfg,"fMRI",1,"s")
    assert len(a)==3
    assert np.allclose(a[0]["low"],b[0]["low"],equal_nan=True)
    assert np.isfinite(a[0]["se"][0,1])


def test_var_direction_and_diagnostics():
    rng=np.random.default_rng(3)
    x=np.zeros((800,3))
    for t in range(1,len(x)):
        x[t,0]=.5*x[t-1,0]+rng.normal()
        x[t,1]=.85*x[t-1,0]+.2*x[t-1,1]+rng.normal(scale=.3)
        x[t,2]=rng.normal()
    with threadpool_limits(limits=1):
        out,model=effective(x,AnalysisConfig(max_lag=1,bootstrap=10))
    assert out["weights"][1,0]>.8 and abs(out["weights"][0,1])<.15
    assert model["stable"] and model["samples"]==799
    assert np.isfinite(out["se"][1,0])


def test_kalman_recovers_known_state_and_handles_missing():
    rng=np.random.default_rng(7)
    n=300
    truth=np.zeros((n,2))
    for t in range(1,n):
        truth[t]=.8*truth[t-1]+rng.normal(scale=np.sqrt(.05),size=2)
    y=truth+rng.normal(scale=.4,size=truth.shape)
    y[100:120]=np.nan
    with threadpool_limits(limits=1):
        out=kalman_smooth(y,np.ones_like(y),np.zeros_like(y),.8,.05,.16)
    assert np.mean((out["state"][np.isfinite(y)]-truth[np.isfinite(y)])**2)<.16
    assert np.isfinite(out["state"]).all()
    assert out["covariance"][110,0,0]>out["covariance"][90,0,0]
    assert np.isnan(out["residual"][110]).all()
    assert np.linalg.eigvalsh(out["covariance"]).min()>0


def test_bold_task_gaps_and_cutoffs():
    t=np.arange(100)*2.
    events=[{"onset":5.,"duration":10.,"trial_type":"task"}]
    design,names=task_design(events,t,2)
    raw=np.column_stack([2*design[:,0]+.1*t,np.sin(t)])
    raw[20:25,0]=np.nan
    original=raw.copy()
    data={"info":{"step":2.,"events":events,"task":"arithmetic","simulated":False,"modality":"fMRI"},
          "values":raw,"time":t,"motion":None,"frame_status":None,"dvars":None}
    cfg=AnalysisConfig(motion_regression=False)
    out,proc=bold_process(data,cfg)
    assert names==["task"] and proc["task_regressors"]==names
    assert np.isnan(out["processed"][20:25,0]).all()
    assert np.allclose(raw,original,equal_nan=True)
    assert np.nanmax(abs(out["residual"][:,0]))<1e-8
    ribbon=frame_quality(data,out)
    assert ribbon["sample_index"][20]==20 and ribbon["valid_fraction"][20]==.5
    q=quality(out,dict(data["info"],node_ids=["a","b"]),proc)
    assert q["nodes"][0]["coverage"]==.95
    with pytest.raises(ValueError,match="Nyquist"):
        bold_process(data,AnalysisConfig(bold_low_pass=.25))


@pytest.fixture
def observations(tmp_path,monkeypatch):
    monkeypatch.setenv("NEURAL_DATA_DIR",str(tmp_path))
    store=LongStore()
    cfg=LongConfig(participants=1,sessions=2,regions=4,time_steps=80)
    doc=store.create(LongCreate(config=cfg,demo_schedule=False,initial_sessions=2))
    import sqlite3
    with sqlite3.connect(tmp_path/"metadata.sqlite3") as db:
        import json
        rows=[json.loads(r[0]) for r in db.execute("SELECT document FROM sim_observations")]
    return tmp_path,doc,rows


def test_persistence_lineage_and_no_truth_reads(observations,monkeypatch):
    root,_,rows=observations
    oid=next(r["observation_id"] for r in rows if r["modality"]=="fMRI")
    original_load=np.load
    def guarded(path,*args,**kwargs):
        assert "ground_truth" not in str(path) and "longitudinal" not in str(path)
        return original_load(path,*args,**kwargs)
    monkeypatch.setattr(np,"load",guarded)
    data=load_input(oid,root)
    with threadpool_limits(limits=1):
        _,meta=reconstruct(data,AnalysisConfig())
    assert meta["status"]=="EXPLORATORY"
    req=AnalysisRequest(observation_id=oid,config=AnalysisConfig(bootstrap=10))
    result=run_analysis(req)
    assert result["status"].startswith("COMPLETED"),result
    assert result["structural"]["status"]=="NOT_ESTIMABLE"
    assert result["artifacts"]["signals.npz"]
    assert run_analysis(req)["analysis_run_id"]==result["analysis_run_id"]
    changed=run_analysis(req.model_copy(update={"config":AnalysisConfig(bootstrap=0)}))
    assert changed["analysis_run_id"]!=result["analysis_run_id"]
    assert AnalysisStore().arrays(result["analysis_run_id"],"latent")["state"].shape==(80,4)


def test_api_and_comparison(observations):
    _,_,rows=observations
    fmri=sorted((r for r in rows if r["modality"]=="fMRI"),key=lambda r:r["session_index"])
    client=TestClient(app)
    assert client.get("/api/analysis/capabilities").status_code==200
    runs=[]
    for row in fmri[:2]:
        res=client.post("/api/analysis/runs",json={"observation_id":row["observation_id"],
                                                  "config":{"bootstrap":0}})
        assert res.status_code==200
        assert res.json()["status"].startswith("COMPLETED"),res.json()
        runs.append(res.json()["analysis_run_id"])
    prefix="/api/analysis/runs/"+runs[0]
    for suffix in ("/quality","/quality/timeline","/signals","/latent-states","/connectivity/functional",
                   "/connectivity/structural","/connectivity/effective","/uncertainty","/network-metrics",
                   "/provenance"):
        assert client.get(prefix+suffix).status_code==200,suffix
    comp=client.post(prefix+"/compare",json={"other_run_id":runs[1],"kind":"functional"})
    assert comp.status_code==200 and len(comp.json()["difference"])==4
    assert client.post("/api/analysis/runs",json={"observation_id":"missing"}).status_code==422
    with pytest.raises(InputUnavailable):
        load_input("missing")


def test_synthetic_eeg_tick_space(observations):
    _,_,rows=observations
    oid=next(r["observation_id"] for r in rows if r["modality"]=="EEG")
    result=run_analysis(AnalysisRequest(observation_id=oid,config=AnalysisConfig(bootstrap=0)))
    assert result["status"].startswith("COMPLETED"),result
    assert result["functional"]["method"]=="pearson"
    assert result["latent"]["status"]=="NOT_ESTIMABLE"
