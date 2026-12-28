"""Persistent analysis runs built exclusively from observation artifacts."""
import hashlib
import json
import platform
import shutil
import tempfile
import threading
from importlib.metadata import version
from pathlib import Path
import numpy as np
from threadpoolctl import threadpool_limits
from .storage import Store
from .observations import now
from .analysis_inputs import load_input
from .analysis_signals import bold_process, eeg_process, quality, frame_quality
from .analysis_connectivity import functional, effective
from .analysis_latent import reconstruct
from .analysis_contracts import (StructuralConnectivityRepresentation,
                                 FunctionalConnectivityRepresentation, EffectiveConnectivityRepresentation)
from .fetch_demo import digest

METHOD_VERSION="1.1.0"
LOCK=threading.RLock()


def clean(value):
    if isinstance(value,np.ndarray):
        return clean(value.tolist())
    if isinstance(value,dict):
        return {str(k):clean(v) for k,v in value.items()}
    if isinstance(value,(list,tuple)):
        return [clean(v) for v in value]
    if isinstance(value,(np.integer,np.bool_)):
        return value.item()
    if isinstance(value,(float,np.floating)):
        return float(value) if np.isfinite(value) else None
    return value


def checksum(value):
    return hashlib.sha256(json.dumps(clean(value),sort_keys=True,separators=(",",":"),
                                     allow_nan=False).encode()).hexdigest()


def software():
    return {"python":platform.python_version(),**{p:version(p) for p in
        ("numpy","scipy","scikit-learn","mne","nilearn")}}


class AnalysisStore(Store):
    def __init__(self,root=None):
        super().__init__(root)
        self.folder=self.root/"analysis_runs"
        self.folder.mkdir(exist_ok=True)
        with self.connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS analysis_runs (id TEXT PRIMARY KEY, document TEXT NOT NULL)")

    def get(self,rid):
        with self.connect() as db:
            row=db.execute("SELECT document FROM analysis_runs WHERE id=?",(rid,)).fetchone()
        return json.loads(row[0]) if row else None

    def list(self):
        with self.connect() as db:
            rows=db.execute("SELECT document FROM analysis_runs ORDER BY id").fetchall()
        return [json.loads(r[0]) for r in rows]

    def put(self,doc):
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO analysis_runs VALUES (?,?)",
                       (doc["analysis_run_id"],json.dumps(clean(doc),allow_nan=False)))

    def arrays(self,rid,kind):
        if kind not in ("signals","functional","effective","latent","quality"):
            raise ValueError("Unknown artifact kind")
        path=self.folder/rid/(kind+".npz")
        if not path.is_file():
            return {}
        with np.load(path,allow_pickle=False) as data:
            return {k:data[k] for k in data.files}


def run_analysis(request,store=None):
    store=store or AnalysisStore()
    data=load_input(request.observation_id,store.root)
    info=data["info"]
    sw=software()
    config=request.config
    identity={"input":info["observation_id"],"files":info["input_files"],
              "source_checksum":info["checksum"],"configuration":config.model_dump(),
              "method_version":METHOD_VERSION,"software":sw}
    rid="ana-"+checksum(identity)[:24]
    with LOCK:
        existing=store.get(rid)
        if existing:
            return existing
        doc={"analysis_run_id":rid,"input_observation_ids":[request.observation_id],
            "participant_id":info["participant_id"],"session_id":info.get("session_id"),
            "session_index":info.get("session_index"),"world_id":info.get("world_id"),
            "dataset_id":info.get("dataset_id"),"modality":info["modality"],"simulated":info["simulated"],
            "input_checksums":info["input_files"],"source_checksum":info["checksum"],
            "configuration":config.model_dump(),"method_version":METHOD_VERSION,"software":sw,
            "atlas_id":info.get("atlas_id"),"atlas_version":info.get("atlas_version"),
            "node_ids":info["node_ids"],"time_unit":info["time_unit"],"input_step":info["step"],
            "task":info.get("task"),"task_events":info["events"],"status":"QUEUED","created_at":now()}
        store.put(doc)
        doc["status"]="RUNNING"
        store.put(doc)
    temp=Path(tempfile.mkdtemp(prefix=rid+"-",dir=store.folder))
    try:
        with threadpool_limits(limits=1):
            arrays,processing=(bold_process(data,config) if info["modality"]=="fMRI" else eeg_process(data,config))
            qc=quality(arrays,info,processing)
            ribbon=frame_quality(data,arrays)
            qc.pop("valid_fraction_by_time")
            fc,fc_meta=functional(arrays["processed"],config,info["modality"],
                (1/processing["sampling_frequency"] if info["modality"]=="EEG" and info["time_unit"]=="s"
                 else info["step"]),info["time_unit"])
            if info["modality"]=="fMRI" and config.effective:
                ec,ec_meta=effective(arrays["processed"],config)
            else:
                ec,ec_meta={},{"status":"NOT_ESTIMABLE","reason":"Effective estimation requires enabled regional analysis."}
            latent,latent_meta=reconstruct(data,config)
        np.savez_compressed(temp/"signals.npz",**arrays)
        quality_arrays={k:v for k,v in ribbon.items() if isinstance(v,np.ndarray)}
        if ribbon.get("source_status") is not None:
            quality_arrays["source_status"]=np.asarray(ribbon["source_status"])
        np.savez_compressed(temp/"quality.npz",**quality_arrays)
        qc["timepoint_annotations"]={k:v for k,v in ribbon.items() if not isinstance(v,np.ndarray)}
        if ribbon.get("source_status") is not None:
            qc["timepoint_annotations"].pop("source_status",None)
        qc["quality_artifact"]="quality.npz"
        if fc:
            np.savez_compressed(temp/"functional.npz",**{f"w{i}_{k}":v for i,w in enumerate(fc)
                for k,v in w.items() if isinstance(v,np.ndarray)})
        if ec:
            np.savez_compressed(temp/"effective.npz",**ec)
        if latent:
            np.savez_compressed(temp/"latent.npz",**latent)
        files={p.name:digest(p) for p in temp.iterdir()}
        structural=StructuralConnectivityRepresentation(status="NOT_ESTIMABLE",reason=
            "Real structural connectivity is unavailable without validated diffusion evidence."
            if not info["simulated"] else
            "Synthetic structural truth is available only in simulator inspection.").model_dump()
        graphs={"structural":structural,
            "functional":FunctionalConnectivityRepresentation(method=fc_meta["method"],
                uncertainty=fc_meta.get("uncertainty","Unavailable")).model_dump(),
            "effective":EffectiveConnectivityRepresentation(method="ridge VAR").model_dump()}
        doc.update(status="COMPLETED_WITH_WARNINGS" if processing["warnings"] else "COMPLETED",
            processing=processing,quality=qc,functional=fc_meta,effective=ec_meta,latent=latent_meta,
            structural=structural,graphs=graphs,
            windows=[{"index":i,"start":w["start"],"stop":w["stop"]} for i,w in enumerate(fc)],
            artifacts=files,uncertainty={
                "measurement":"See node coverage and source quality; no calibrated noise estimate.",
                "sampling":fc_meta.get("uncertainty","Unavailable"),
                "estimation":"Bootstrap intervals where at least ten replicates are available.",
                "model":"Compare configurations to assess sensitivity; latent covariance is conditional on assumptions.",
                "missingness":qc["missingness"],"significance":"No edge p-values are estimated."},
            completed_at=now())
        dest=store.folder/rid
        temp.rename(dest)
    except (ValueError,ArithmeticError,np.linalg.LinAlgError) as exc:
        doc.update(status="FAILED",error=str(exc),completed_at=now(),artifacts={})
    except Exception as exc:
        doc.update(status="FAILED",error=f"{type(exc).__name__}: {exc}",completed_at=now(),artifacts={})
    finally:
        if temp.exists():
            shutil.rmtree(temp)
    store.put(doc)
    return clean(doc)
