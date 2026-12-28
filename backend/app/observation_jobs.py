import json
import os
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from .observations import ObservationStore, ProcessingConfig, identifier, now, new_job, SCHEMA
from .fetch_demo import digest

executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix="acquisition")

def recover(store):
    for job in store.list("acquisition_jobs"):
        if job["status"] in ("queued","running"):
            job.update(status="interrupted",error="Service restarted before completion",finished_at=now())
            store.put("acquisition_jobs",job["job_id"],job)

def enqueue(store, kind, target, function):
    job=new_job(store,kind,target)
    def run():
        job.update(status="running",started_at=now())
        store.put("acquisition_jobs",job["job_id"],job)
        try:
            result=function()
            job.update(status="complete",result=result)
        except Exception as exc:
            job.update(status="failed",error=str(exc))
        job["finished_at"]=now()
        store.put("acquisition_jobs",job["job_id"],job)
    executor.submit(run)
    return job

def process(store: ObservationStore, acq, config: ProcessingConfig):
    atlas_dir=store.root/"atlases"/"schaefer2018"
    atlas_hashes={}
    if acq["modality"]=="fMRI":
        from .fetch_demo import ATLAS_NAME, LUT_NAME
        for name in (ATLAS_NAME,LUT_NAME,"MNI152_T1_1mm_brain.nii.gz"):
            atlas_hashes[name]=digest(atlas_dir/name)
    oid=identifier("obs",{"acquisition":acq["acquisition_id"],"config":config.model_dump(),
                          "schema":SCHEMA,"atlas":atlas_hashes})
    old=store.get("observations",oid)
    if old:
        return {"observation_id":oid}
    temporary=Path(tempfile.mkdtemp(prefix=oid+".",dir=store.artifacts))
    if acq["modality"]=="fMRI":
        from .fmri import process_fmri
        artifact=process_fmri(acq,config,temporary,atlas_dir)
    elif acq["modality"]=="EEG":
        from .eeg import process_eeg
        artifact=process_eeg(acq,temporary)
    else:
        raise ValueError("Unsupported modality")
    artifact.observation_id=oid
    artifact.storage_location=oid
    artifact.checksum=__import__("hashlib").sha256(
        json.dumps(artifact.provenance["file_checksums"],sort_keys=True).encode()).hexdigest()
    final=store.artifacts/oid
    if final.exists():
        raise ValueError("Artifact directory already exists without a database record")
    os.rename(temporary,final)
    store.put("observations",oid,artifact.model_dump(mode="json"))
    return {"observation_id":oid}
