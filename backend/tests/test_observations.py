import csv
import json
import nibabel as nib
import numpy as np
import pytest
from fastapi.testclient import TestClient
from app.atlas import regions
from app.fetch_demo import ATLAS_NAME, LUT_NAME, digest
from app.fmri import inspect_image, load_confounds, process_fmri, discover
from app.main import app
from app.observations import ObservationStore, ProcessingConfig

def fixture_images(tmp_path, monkeypatch):
    root=tmp_path/"bids"
    func=root/"sub-01"/"func"
    func.mkdir(parents=True)
    (root/"dataset_description.json").write_text(json.dumps({"Name":"Unit test","BIDSVersion":"1.9.0"}))
    (root/"participants.tsv").write_text("participant_id\nsub-01\n")
    affine=np.diag([2.,2.,2.,1.])
    labels=np.zeros((5,4,3),dtype=np.int16)
    for i,r in enumerate(regions()):
        labels.flat[i]=int(r.region_id.split("-")[1])
    data=np.stack([100+labels.astype(float)+t for t in range(12)],axis=-1).astype("float32")
    path=func/"sub-01_task-test_run-01_bold.nii.gz"
    nib.save(nib.Nifti1Image(data,affine),path)
    (func/"sub-01_task-test_run-01_bold.json").write_text(json.dumps({"RepetitionTime":2.5}))
    (func/"sub-01_task-test_run-01_events.tsv").write_text("onset\tduration\n0\t1\n")
    anat=root/"sub-01"/"anat"
    anat.mkdir()
    nib.save(nib.Nifti1Image(np.ones((5,4,3)),affine),anat/"sub-01_T1w.nii.gz")
    atlas=tmp_path/"atlas"
    atlas.mkdir()
    nib.save(nib.Nifti1Image(labels,affine),atlas/ATLAS_NAME)
    nib.save(nib.Nifti1Image(labels,affine),atlas/"MNI152_T1_1mm_brain.nii.gz")
    with (atlas/LUT_NAME).open("w",newline="") as f:
        writer=csv.writer(f)
        writer.writerow(["ROI Label","ROI Name","R","A","S"])
        for r in regions():
            writer.writerow([int(r.region_id.split("-")[1]),r.canonical_name,0,0,0])
    def fake_alignment(img,t1,atlas_path,template,out):
        nib.save(nib.Nifti1Image(labels,affine),out/"aligned_labels.nii.gz")
        return {"review_status":"test_fixture","limitations":["Unit-test alignment"]}
    monkeypatch.setattr("app.fmri.align_raw",fake_alignment)
    monkeypatch.setattr("app.fmri.verify_atlas",lambda directory: None)
    return root,atlas,path

def test_extraction_provenance_and_timing(tmp_path,monkeypatch):
    root,atlas,path=fixture_images(tmp_path,monkeypatch)
    store=ObservationStore(tmp_path/"storage")
    acq=discover(root,"fixture","1",store)[0]
    assert acq["participant_id"]=="fixture:sub-01"
    assert acq["session_id"]=="fixture:sub-01:unlabelled"
    assert acq["task"]=="test" and acq["run"]=="01"
    assert acq["source_files"][0]["sha256"]==digest(path)
    out=tmp_path/"obs-test"
    out.mkdir()
    artifact=process_fmri(acq,ProcessingConfig(),out,atlas)
    signal=np.load(out/"signal.npy")
    assert signal.shape==(12,20)
    np.testing.assert_allclose(np.load(out/"time.npy"),np.arange(12)*2.5)
    assert artifact.region_ids==[r.region_id for r in regions()]
    assert artifact.quality_metrics["valid_regions"]==20
    assert artifact.uncertainty_descriptors["model"]["kind"]=="unavailable"
    assert np.load(out/"valid.npy").all()

def test_confounds_and_missing(tmp_path):
    with pytest.raises(ValueError,match="confounds file"):
        load_confounds(None,2,ProcessingConfig(motion_regression=True))
    path=tmp_path/"confounds.tsv"
    path.write_text("framewise_displacement\ttrans_x\nn/a\t0\n0.8\t1\n")
    fd,selected,rejected,_=load_confounds(path,2,ProcessingConfig())
    assert np.isnan(fd[0]) and fd[1]==0.8
    assert not selected and "trans_x" in rejected
    with pytest.raises(ValueError,match="rows"):
        load_confounds(path,3,ProcessingConfig())
    with pytest.raises(ValueError,match="six"):
        load_confounds(path,2,ProcessingConfig(motion_regression=True))

def test_invalid_timing(tmp_path):
    path=tmp_path/"bold.nii.gz"
    nib.save(nib.Nifti1Image(np.ones((3,3,3,4)),np.eye(4)),path)
    with pytest.raises(ValueError,match="RepetitionTime"):
        inspect_image(path,{})
    with pytest.raises(ValueError,match="VolumeTiming"):
        inspect_image(path,{"VolumeTiming":[0,1,1,3]})

def test_observation_api_bounds(tmp_path,monkeypatch):
    monkeypatch.setenv("NEURAL_DATA_DIR",str(tmp_path))
    store=ObservationStore()
    folder=store.artifacts/"obs-test"
    folder.mkdir()
    np.save(folder/"signal.npy",np.array([[1.,np.nan],[2.,3.]]))
    np.save(folder/"time.npy",np.array([0.,2.]))
    np.save(folder/"frame_status.npy",np.array(["valid","valid"]))
    np.save(folder/"valid.npy",np.array([[True,False],[True,True]]))
    store.put("observations","obs-test",{"observation_id":"obs-test","modality":"fMRI",
        "region_ids":["a","b"],"data_shape":[2,2],"data_units":"BOLD"})
    client=TestClient(app)
    response=client.get("/api/observations/obs-test/timeseries",params={"columns":"a,b"})
    assert response.status_code==200
    assert response.json()["values"]==[[1.,None],[2.,3.]]
    assert client.get("/api/observations/obs-test/timeseries?columns=bad").status_code==422
    assert client.get("/api/observations/obs-test/timeseries?stop=3").status_code==422
    assert client.get("/api/observations/missing").status_code==404
    assert client.get("/api/downloads/manifest").json()["files"]==[]
    assert client.post("/api/downloads",json={"modality":"unsupported"}).status_code==422
    assert client.get("/api/worlds").status_code==200
