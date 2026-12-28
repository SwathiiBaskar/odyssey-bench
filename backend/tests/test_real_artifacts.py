"""Validate locally acquired demonstrations when present, without network access."""
import json
import sqlite3
from pathlib import Path
import nibabel as nib
import numpy as np
import pytest
from app.fetch_demo import digest, verify_atlas
from app.models import resolved_data_dir

ROOT=resolved_data_dir()
DB=ROOT/"metadata.sqlite3"

def artifact(modality):
    if not DB.exists():
        pytest.skip("No local demonstration database")
    with sqlite3.connect(DB) as db:
        try:
            rows=db.execute("SELECT document FROM observations").fetchall()
        except sqlite3.OperationalError:
            pytest.skip("No local observation artifacts")
    matches=[json.loads(r[0]) for r in rows if json.loads(r[0])["modality"]==modality]
    if not matches:
        pytest.skip("No local "+modality+" artifact")
    return matches[0]

def validate_files(doc):
    folder=ROOT/"observations"/doc["observation_id"]
    for name,checksum in doc["provenance"]["file_checksums"].items():
        assert digest(folder/name)==checksum
    for source in doc["source_files"]:
        assert digest(Path(source["path"]))==source["sha256"]
    signal=np.load(folder/"signal.npy")
    valid=np.load(folder/"valid.npy")
    times=np.load(folder/"time.npy")
    assert list(signal.shape)==doc["data_shape"]
    assert valid.shape==signal.shape
    assert np.isfinite(signal[valid]).all() and np.isnan(signal[~valid]).all()
    assert len(times)==signal.shape[0] and np.all(np.diff(times)>0)
    return folder,signal,times

def test_local_fmri_artifact():
    doc=artifact("fMRI")
    folder,signal,times=validate_files(doc)
    verify_atlas(ROOT/"atlases"/"schaefer2018")
    assert signal.shape==(210,20)
    assert len(doc["region_ids"])==signal.shape[1]
    np.testing.assert_allclose(times,np.arange(210)*2.1)
    labels=nib.load(folder/"aligned_labels.nii.gz")
    bold=nib.load(Path(doc["source_files"][0]["path"]))
    assert labels.shape==bold.shape[:3]
    np.testing.assert_allclose(labels.affine,bold.affine,atol=1e-3)
    assert doc["quality_metrics"]["valid_regions"]==18

def test_local_eeg_artifact():
    import mne
    doc=artifact("EEG")
    _,signal,times=validate_files(doc)
    raw=mne.io.read_raw_edf(doc["source_files"][0]["path"],preload=False,verbose="ERROR")
    assert doc["sampling_frequency"]==raw.info["sfreq"]
    assert len(doc["channel_ids"])==signal.shape[1]
    assert all(c in raw.ch_names for c in doc["channel_ids"])
    np.testing.assert_allclose(times[:10],raw.times[:10])
    np.testing.assert_allclose(signal[:10,0],raw.get_data(picks=[doc["channel_ids"][0]],start=0,stop=10)[0],
                               rtol=1e-5,atol=1e-12)
    assert doc["participant_id"].startswith("eegmmidb:")
