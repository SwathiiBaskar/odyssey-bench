"""Independent EDF sensor-space observations using MNE."""
from pathlib import Path
import platform
import mne
import numpy as np
from .fetch_demo import digest
from .observations import ObservationArtifact, identifier, now, save_arrays, artifact_files

def discover_eeg(path: Path, store):
    path=path.resolve()
    # PhysioNet identifiers are preserved from the recording name.
    import re
    match=re.fullmatch(r"(S\d{3})(R\d{2})\.edf",path.name,re.IGNORECASE)
    if not match:
        raise ValueError("Expected a PhysioNet S001R01.edf recording")
    raw=mne.io.read_raw_edf(str(path),preload=False,verbose="ERROR")
    sub,run=match.groups()
    checksum=digest(path)
    aid=identifier("acq",{"dataset":"eegmmidb","version":"1.0.0","file":path.name,"sha256":checksum})
    doc={"acquisition_id":aid,"dataset_id":"eegmmidb","dataset_version":"1.0.0",
        "cohort_id":"eegmmidb","participant_id":"eegmmidb:"+sub,
        "session_id":"eegmmidb:"+sub+":unspecified","modality":"EEG","task":None,"run":run,
        "source_files":[{"path":str(path),"relative_path":sub+"/"+path.name,"sha256":checksum}],
        "eeg_path":str(path),"acquisition_metadata":{"sampling_frequency":float(raw.info["sfreq"]),
        "channel_ids":raw.ch_names,"channel_types":raw.get_channel_types(),
        "bad_channels":raw.info["bads"],"sample_count":int(raw.n_times),
        "reference":"Not documented in EDF","highpass":float(raw.info["highpass"]),
        "lowpass":float(raw.info["lowpass"])},"spatial_status":"sensor_space"}
    store.put("acquisitions",aid,doc)
    return doc

def process_eeg(acq, out: Path):
    path=Path(acq["eeg_path"])
    if digest(path)!=acq["source_files"][0]["sha256"]:
        raise ValueError("EEG source checksum changed")
    raw=mne.io.read_raw_edf(str(path),preload=False,verbose="ERROR")
    picks=mne.pick_types(raw.info,eeg=True,exclude=[])
    if not len(picks):
        raise ValueError("No EEG channels")
    signal=raw.get_data(picks=picks).T
    names=[raw.ch_names[i] for i in picks]
    valid=np.isfinite(signal)
    status=np.where(valid.all(axis=1),"valid","missing")
    times=raw.times
    stats=[]
    for i,name in enumerate(names):
        x=signal[valid[:,i],i]
        sd=float(x.std()) if x.size else None
        stats.append({"channel_id":name,"bad_source":name in raw.info["bads"],"std_volts":sd,
            "flat":bool(sd is not None and sd<1e-12),"missing_samples":int((~valid[:,i]).sum())})
    montage=raw.get_montage()
    positions=montage.get_positions()["ch_pos"] if montage else {}
    save_arrays(out,signal,times,status,valid)
    hashes=artifact_files(out)
    return ObservationArtifact(observation_id=out.name.split(".")[0],dataset_id="eegmmidb",
        cohort_id="eegmmidb",participant_id=acq["participant_id"],session_id=acq["session_id"],
        acquisition_id=acq["acquisition_id"],modality="EEG",run=acq["run"],
        source_files=acq["source_files"],acquisition_metadata={**acq["acquisition_metadata"],
            "positions_m":{k:list(map(float,v)) for k,v in positions.items() if k in names}},
        spatial_reference="sensor space",channel_ids=names,sampling_frequency=float(raw.info["sfreq"]),
        data_shape=list(signal.shape),axis_names=["time","channel"],data_units="V",
        processing_configuration={"filters":"none","reference":"source unchanged"},
        preprocessing_status="source sensor signals",quality_metrics={"channels":stats,
            "duration_seconds":float(raw.n_times/raw.info["sfreq"]),"channel_count":len(names),
            "bad_channel_count":len(raw.info["bads"])},
        missingness_summary={"invalid_cells":int((~valid).sum())},
        uncertainty_descriptors={"measurement":{"kind":"descriptive","note":"Channel SD is not noise"},
            "missingness":{"invalid_cells":int((~valid).sum())},
            "processing":{"kind":"qualitative","note":"No additional filtering or re-referencing"},
            "model":{"kind":"unavailable"},"provenance":{"kind":"qualitative","reference":"unknown"}},
        provenance={"source_files":acq["source_files"],"file_checksums":hashes,
            "software":{"mne":mne.__version__,"numpy":np.__version__,"python":platform.python_version()},
            "processing_steps":["EDF read","EEG channel selection","quality assessment"]},
        storage_location=out.name.split(".")[0],checksum=identifier("files",hashes),created_at=now())
