"""BIDS BOLD discovery, explicit spatial alignment and regional extraction."""
import csv
import json
import platform
from importlib.metadata import version
from pathlib import Path
import nibabel as nib
import numpy as np
from nilearn.maskers import NiftiLabelsMasker
from nilearn.signal import clean
from .atlas import regions
from .bids import acquisition_metadata
from .fetch_demo import digest, ATLAS_NAME, LUT_NAME, verify_atlas
from .observations import (ObservationArtifact, ProcessingConfig, identifier, now,
                           save_arrays, artifact_files)
from .registration import align_raw

def inspect_image(path, metadata):
    img = nib.load(str(path))
    if len(img.shape) != 4 or img.shape[3] < 2:
        raise ValueError("BOLD must be a 4D image with at least two volumes")
    affine = img.affine
    if not np.isfinite(affine).all() or abs(np.linalg.det(affine[:3,:3])) < 1e-8:
        raise ValueError("Invalid BOLD affine")
    xyz_unit, time_unit = img.header.get_xyzt_units()
    if xyz_unit not in ("mm", "unknown"):
        raise ValueError("Convert spatial units to millimetres before processing")
    n = img.shape[3]
    if "VolumeTiming" in metadata:
        times = np.asarray(metadata["VolumeTiming"], dtype=float)
        if times.shape != (n,) or not np.isfinite(times).all() or np.any(np.diff(times)<=0):
            raise ValueError("Invalid VolumeTiming")
        tr = float(np.median(np.diff(times))) if np.allclose(np.diff(times),np.median(np.diff(times))) else None
    else:
        tr = metadata.get("RepetitionTime")
        if tr is None:
            zoom = float(img.header.get_zooms()[3])
            scale = {"sec":1,"msec":0.001,"usec":0.000001}.get(time_unit)
            tr = zoom*scale if scale else None
        if tr is None or not np.isfinite(tr) or tr <= 0:
            raise ValueError("A documented RepetitionTime or VolumeTiming is required")
        tr = float(tr)
        times = np.arange(n,dtype=float)*tr
    return img, times, tr, {"shape":list(img.shape),"affine":affine.tolist(),
        "voxel_sizes":list(map(float,nib.affines.voxel_sizes(affine))),
        "orientation":list(nib.aff2axcodes(affine)),"spatial_units":xyz_unit,
        "header_time_units":time_unit,"repetition_time":tr}

def entities(path):
    return dict(x.split("-",1) for x in path.name.split(".")[0].split("_") if "-" in x)

def discover(root: Path, dataset_id: str, version: str, store):
    root = root.resolve()
    desc = json.loads((root/"dataset_description.json").read_text(encoding="utf-8-sig"))
    result = []
    for path in sorted(root.glob("sub-*/**/*_bold.nii*")):
        if not path.name.endswith((".nii",".nii.gz")) or not path.is_file():
            continue
        ent = entities(path)
        sub, ses = ent.get("sub"), ent.get("ses")
        if not sub:
            continue
        rel = path.relative_to(root).as_posix()
        side = acquisition_metadata(root,path)
        _, _, _, spatial = inspect_image(path,side["values"])
        prefix = path.name.split("_bold.")[0]
        related = [root/p for p in side["sidecars"]]
        related += [p for p in path.parent.glob(prefix+"_events.*") if p.is_file()]
        t1dir = root/("sub-"+sub)
        if ses:
            t1dir = t1dir/("ses-"+ses)
        t1s = sorted((t1dir/"anat").glob("*_T1w.nii*"))
        t1 = t1s[0] if len(t1s)==1 else None
        if t1:
            related.append(t1)
            related += [root/p for p in acquisition_metadata(root,t1)["sidecars"]]
        confounds = sorted(root.glob("derivatives/**/"+prefix+"_desc-confounds_timeseries.tsv"))
        confound = confounds[0] if len(confounds)==1 else None
        if confound:
            related.append(confound)
        all_files = [path]+sorted(set(related)-{path})
        sources = [{"path":str(p),"relative_path":p.relative_to(root).as_posix(),
                    "sha256":digest(p)} for p in all_files]
        aid=identifier("acq",{"dataset":dataset_id,"version":version,"path":rel,
                              "sha256":sources[0]["sha256"]})
        pid=dataset_id+":sub-"+sub
        doc={"acquisition_id":aid,"dataset_id":dataset_id,"dataset_version":version,
             "cohort_id":dataset_id,"participant_id":pid,
             "session_id":pid+":"+("ses-"+ses if ses else "unlabelled"),
             "modality":"fMRI","task":ent.get("task"),"run":ent.get("run"),
             "bids_entities":ent,"source_files":sources,"bold_path":str(path),
             "t1_path":str(t1) if t1 else None,"confounds_path":str(confound) if confound else None,
             "acquisition_metadata":side["values"],"sidecars":side["sidecars"],
             "image":spatial,"dataset_description":desc,"spatial_status":"native_unregistered"}
        store.put("acquisitions",aid,doc)
        result.append(doc)
    return result

def load_confounds(path, n, config):
    fd = np.full(n,np.nan)
    selected = []
    rejected = {}
    regressors = None
    if not path:
        if config.motion_regression:
            raise ValueError("Motion regression requires a matching confounds file")
        return fd, selected, rejected, regressors
    with open(path,encoding="utf-8-sig",newline="") as f:
        reader=csv.DictReader(f,delimiter="\t")
        rows=list(reader)
        names=reader.fieldnames or []
    if len(rows)!=n:
        raise ValueError("Confound rows do not match BOLD volumes")
    def column(name):
        values=[]
        for row in rows:
            try:
                values.append(float(row[name]))
            except (ValueError,TypeError,KeyError):
                values.append(np.nan)
        return np.asarray(values)
    if "framewise_displacement" in names:
        fd=column("framewise_displacement")
    motion={"trans_x","trans_y","trans_z","rot_x","rot_y","rot_z"}
    cols=[]
    for name in names:
        if not config.motion_regression or name not in motion:
            rejected[name]="Not selected by motion-only configuration"
            continue
        v=column(name)
        if not np.isfinite(v).all():
            rejected[name]="Missing or nonfinite values"
            continue
        selected.append(name)
        cols.append(v)
    if config.motion_regression and len(selected)!=6:
        raise ValueError("Motion regression requires all six finite motion columns")
    if cols:
        regressors=np.column_stack(cols)
    return fd,selected,rejected,regressors

def process_fmri(acq, config: ProcessingConfig, out: Path, atlas_dir: Path):
    verify_atlas(atlas_dir)
    for source in acq["source_files"]:
        if digest(Path(source["path"])) != source["sha256"]:
            raise ValueError("Source changed since discovery: "+source["relative_path"])
    if config.high_pass and config.low_pass and config.high_pass >= config.low_pass:
        raise ValueError("High-pass frequency must be below low-pass frequency")
    img,times,tr,spatial=inspect_image(Path(acq["bold_path"]),acq["acquisition_metadata"])
    if (config.high_pass or config.low_pass) and (tr is None or
            max(config.high_pass or 0,config.low_pass or 0) >= 0.5/tr):
        raise ValueError("Filtering requires uniform timing and frequencies below Nyquist")
    atlas_path=atlas_dir/ATLAS_NAME
    lut_path=atlas_dir/LUT_NAME
    template=atlas_dir/"MNI152_T1_1mm_brain.nii.gz"
    with lut_path.open(encoding="utf-8-sig",newline="") as f:
        lut={int(row["ROI Label"]):row["ROI Name"] for row in csv.DictReader(f)}
    subset=regions()
    label_ids=[int(r.region_id.split("-")[1]) for r in subset]
    if any(lut.get(i)!=r.canonical_name for i,r in zip(label_ids,subset)):
        raise ValueError("Atlas lookup table disagrees with platform region IDs")
    atlas=nib.load(str(atlas_path))
    atlas_values=np.asanyarray(atlas.dataobj)
    if atlas_values.ndim!=3 or not np.isfinite(atlas.affine).all() or not np.isin(atlas_values,np.arange(101)).all():
        raise ValueError("Invalid Schaefer 100 label image")
    if config.registration=="raw_affine":
        if not acq["t1_path"]:
            raise ValueError("Raw registration requires one matching T1w image")
        registration=align_raw(img,Path(acq["t1_path"]),atlas_path,template,out)
        aligned=nib.load(str(out/"aligned_labels.nii.gz"))
    else:
        raise ValueError("Documented standard-space inputs require an explicit spatial attestation")
    if aligned.shape!=img.shape[:3] or not np.allclose(aligned.affine,img.affine,atol=1e-3):
        raise ValueError("Aligned label grid does not match BOLD grid")
    labels=np.asarray(aligned.dataobj)
    counts=[int(np.sum(labels==i)) for i in label_ids]
    if not any(counts):
        raise ValueError("No atlas parcels intersect the BOLD grid")
    labels=np.where(np.isin(labels,label_ids),labels,0).astype(np.int16)
    raw=img.get_fdata(dtype=np.float32)
    finite=np.isfinite(raw)
    safe=nib.Nifti1Image(np.nan_to_num(raw,nan=0,posinf=0,neginf=0),img.affine)
    label_img=nib.Nifti1Image(labels,img.affine)
    masker=NiftiLabelsMasker(labels_img=label_img, resampling_target=None, strategy="mean",
        smoothing_fwhm=config.smoothing_fwhm, standardize=False, detrend=False, reports=False)
    extracted=masker.fit_transform(safe)
    lookup={int(v):int(k) for k,v in masker.region_ids_.items() if isinstance(k,(int,np.integer))}
    n=img.shape[3]
    signal=np.full((n,len(subset)),np.nan)
    valid=np.zeros(signal.shape,dtype=bool)
    for col,label in enumerate(label_ids):
        if counts[col] and label in lookup:
            signal[:,col]=extracted[:,lookup[label]]
            valid[:,col]=finite[labels==label,:].all(axis=0) & np.isfinite(signal[:,col])
    fd,selected,rejected,confounds=load_confounds(acq["confounds_path"],n,config)
    censored=np.isfinite(fd) & (fd>config.fd_threshold) if config.fd_threshold is not None else np.zeros(n,bool)
    present=np.array(counts)>0
    missing_frames=~valid[:,present].all(axis=1)
    status=np.full(n,"valid",dtype="U24")
    status[missing_frames]="missing"
    status[censored]="censored"
    good=~(missing_frames|censored)
    if good.sum()<5:
        raise ValueError("Fewer than five usable volumes")
    if config.detrend or config.standardize or config.high_pass or config.low_pass or confounds is not None:
        working=signal[:,present].copy()
        working[~good]=0
        cleaned=clean(working, detrend=config.detrend,
            standardize="zscore_sample" if config.standardize else False,
            high_pass=config.high_pass,low_pass=config.low_pass,t_r=tr,
            confounds=confounds,sample_mask=np.flatnonzero(good),ensure_finite=False)
        signal[np.ix_(good,present)]=cleaned
    valid[~good,:]=False
    signal[~valid]=np.nan
    stats=[]
    for i,region in enumerate(subset):
        x=signal[valid[:,i],i]
        mean=float(x.mean()) if x.size else None
        sd=float(x.std(ddof=1)) if x.size>1 else None
        stats.append({"region_id":region.region_id,"voxels":counts[i],"valid_frames":int(x.size),
            "mean":mean,"std":sd,"tsnr":mean/sd if sd and mean is not None and not config.standardize else None})
    np.save(out/"fd.npy",fd,allow_pickle=False)
    save_arrays(out,signal,times,status,valid)
    file_hashes=artifact_files(out)
    oid=out.name.split(".")[0]
    quality={"volume_count":n,"valid_frames":int(good.sum()),"censored_frames":int(censored.sum()),
        "valid_regions":int(present.sum()),"total_regions":len(subset),"regions":stats,
        "fd_available":bool(np.isfinite(fd).any()),
        "mean_fd":float(fd[np.isfinite(fd)].mean()) if np.isfinite(fd).any() else None,
        "voxel_sizes":spatial["voxel_sizes"],"spatial_review":registration["review_status"]}
    missing={"missing_regions":[r.region_id for r,c in zip(subset,counts) if not c],
        "censored_indices":np.flatnonzero(censored).tolist(),
        "missing_indices":np.flatnonzero(missing_frames).tolist(),
        "invalid_cells":int((~valid).sum()),"censor_reason":"FD threshold" if censored.any() else None}
    uncertainty={"measurement":{"kind":"descriptive","regional_std":"quality_metrics.regions",
            "note":"Signal variability is not measurement noise"},
        "missingness":{"valid_region_fraction":float(present.mean()),"valid_frame_fraction":float(good.mean())},
        "processing":{"kind":"qualitative","limitations":registration["limitations"]},
        "model":{"kind":"unavailable","reason":"No statistical estimation model"},
        "provenance":{"kind":"qualitative","registration_review":"required",
            "confounds_available":bool(acq["confounds_path"])}}
    provenance={"source_files":acq["source_files"],"atlas_sha256":digest(atlas_path),
        "lut_sha256":digest(lut_path),"template_sha256":digest(template),
        "atlas_subset":{"label_ids":label_ids,"reason":"Increment 1 balanced bilateral network subset",
                        "full_atlas_parcels":100},
        "registration":registration,"selected_confounds":selected,"rejected_confounds":rejected,
        "file_checksums":file_hashes,"processing_steps":["spatial validation","registration",
        "nearest-neighbour label resampling","NiftiLabelsMasker mean","configured temporal processing",
        "quality assessment"],"software":{"python":platform.python_version(),
        **{name:version(name) for name in ("nibabel","nilearn","SimpleITK","numpy","scipy")}}}
    return ObservationArtifact(observation_id=oid,dataset_id=acq["dataset_id"],cohort_id=acq["cohort_id"],
        participant_id=acq["participant_id"],session_id=acq["session_id"],acquisition_id=acq["acquisition_id"],
        modality="fMRI",task=acq["task"],run=acq["run"],source_files=acq["source_files"],
        acquisition_metadata={**acq["acquisition_metadata"],"image":spatial},
        spatial_reference="native BOLD; labels transformed from FSLMNI152",
        atlas_id="Schaefer2018-100-7",atlas_version="2018",region_ids=[r.region_id for r in subset],
        repetition_time=tr,data_shape=list(signal.shape),axis_names=["time","region"],
        data_units="z-score" if config.standardize else "BOLD signal (source intensity units)",
        processing_configuration=config.model_dump(),preprocessing_status="affine_registered_review_required",
        quality_metrics=quality,missingness_summary=missing,uncertainty_descriptors=uncertainty,
        provenance=provenance,storage_location=oid,checksum=identifier("files",file_hashes),created_at=now())
