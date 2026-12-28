"""Reviewable QC and rigid realignment derivatives for existing real observations."""

import json
import shutil
from pathlib import Path
import numpy as np
import nibabel as nib
from scipy.spatial.transform import Rotation
from .fetch_demo import digest
from .observations import ObservationStore, save_arrays, artifact_files, now
from .long_store import LongStore
from .long_engine import hash_value
from .registration import as_sitk

QC_VERSION = "3.0.0"


def header_report(img):
    affine = img.affine
    q, qcode = img.get_qform(coded=True)
    s, scode = img.get_sform(coded=True)
    valid = bool(np.isfinite(affine).all() and abs(np.linalg.det(affine[:3, :3])) > 1e-8)
    corners = np.array(np.meshgrid(*[(0, max(0, n - 1)) for n in img.shape[:3]])).reshape(3, -1).T
    world = nib.affines.apply_affine(affine, corners) if valid else np.zeros_like(corners, dtype=float)
    back = nib.affines.apply_affine(np.linalg.inv(affine), world) if valid else corners + np.inf
    discrepancy = float(np.max(np.abs(q - s))) if qcode and scode else None
    warnings = []
    if not qcode or not scode:
        warnings.append("One or both coded transforms are absent")
    if discrepancy is not None and discrepancy > 1e-2:
        warnings.append("qform and sform disagree")
    if img.shape[2] < 32:
        warnings.append("Limited slice coverage requires anatomical review")
    return {
        "shape": list(img.shape),
        "orientation": list(nib.aff2axcodes(affine)) if valid else [],
        "affine_valid": valid,
        "affine": affine.tolist(),
        "qform_code": int(qcode),
        "sform_code": int(scode),
        "qform_sform_max_difference": discrepancy,
        "voxel_sizes_mm": nib.affines.voxel_sizes(affine).tolist(),
        "fov_mm": (nib.affines.voxel_sizes(affine) * img.shape[:3]).tolist(),
        "world_bounds_mm": [world.min(axis=0).tolist(), world.max(axis=0).tolist()],
        "roundtrip_max_voxels": float(np.max(np.abs(back - corners))) if valid else None,
        "warnings": warnings,
    }


def motion_correct(img):
    import SimpleITK as sitk

    sitk.ProcessObject.SetGlobalDefaultNumberOfThreads(2)
    raw = img.get_fdata(dtype=np.float32)
    fixed = as_sitk(raw[..., 0], img.affine)
    mask = raw[..., 0] > np.percentile(raw[..., 0], 55)
    corrected = np.empty_like(raw)
    corrected[..., 0] = raw[..., 0]
    motion = np.zeros((raw.shape[3], 6))
    center = fixed.TransformContinuousIndexToPhysicalPoint(tuple((v - 1) / 2 for v in fixed.GetSize()))
    for i in range(1, raw.shape[3]):
        moving = as_sitk(raw[..., i], img.affine)
        tx = sitk.Euler3DTransform()
        tx.SetCenter(center)
        method = sitk.ImageRegistrationMethod()
        method.SetMetricAsMeanSquares()
        method.SetMetricFixedMask(sitk.Cast(as_sitk(mask, img.affine), sitk.sitkUInt8))
        method.SetInterpolator(sitk.sitkLinear)
        method.SetOptimizerAsRegularStepGradientDescent(1.0, 0.02, 30, 1e-5)
        method.SetOptimizerScalesFromPhysicalShift()
        method.SetShrinkFactorsPerLevel([2, 1])
        method.SetSmoothingSigmasPerLevel([1, 0])
        method.SmoothingSigmasAreSpecifiedInPhysicalUnitsOn()
        method.SetInitialTransform(tx, inPlace=False)
        result = method.Execute(fixed, moving)
        transform = sitk.Euler3DTransform(result.GetBackTransform())
        matrix = np.array(transform.GetMatrix()).reshape(3, 3)
        motion[i, :3] = transform.GetTranslation()
        motion[i, 3:] = Rotation.from_matrix(matrix).as_rotvec()
        resampled = sitk.Resample(moving, fixed, transform, sitk.sitkLinear, 0, sitk.sitkFloat32)
        corrected[..., i] = sitk.GetArrayFromImage(resampled).transpose(2, 1, 0)
    fd = np.zeros(raw.shape[3])
    fd[1:] = np.abs(np.diff(motion[:, :3], axis=0)).sum(axis=1) + 50 * np.abs(
        np.diff(motion[:, 3:], axis=0)
    ).sum(axis=1)
    return corrected, motion, fd, mask


def dvars(data, mask):
    flat = data[mask, :].astype(np.float64)
    return np.r_[0.0, np.sqrt(np.mean(np.diff(flat, axis=1) ** 2, axis=0))]


def spatial_report(img, obs, folder, root):
    import SimpleITK as sitk

    header = header_report(img)
    labels_img = nib.load(str(folder / "aligned_labels.nii.gz"))
    labels = np.asarray(labels_img.dataobj)
    grid = labels_img.shape == img.shape[:3] and np.allclose(labels_img.affine, img.affine, atol=1e-3)
    atlas_path = (
        root / "atlases" / "schaefer2018" / "Schaefer2018_100Parcels_7Networks_order_FSLMNI152_1mm.nii.gz"
    )
    atlas = nib.load(str(atlas_path))
    transform = sitk.ReadTransform(str(folder / "epi_to_mni.h5"))
    inverse = transform.GetInverse()
    rebuilt = sitk.Resample(
        sitk.ReadImage(str(atlas_path), sitk.sitkUInt16),
        sitk.ReadImage(str(folder / "aligned_labels.nii.gz")),
        transform,
        sitk.sitkNearestNeighbor,
        0,
        sitk.sitkUInt16,
    )
    transform_match = bool(np.array_equal(sitk.GetArrayFromImage(rebuilt).transpose(2, 1, 0), labels))
    atlas_data = np.asarray(atlas.dataobj)
    coverage = []
    for rid in obs["region_ids"]:
        label = int(rid.split("-")[-1])
        count = int((labels == label).sum())
        entry = {"region_id": rid, "aligned_voxels": count, "cause": "represented" if count else "unresolved"}
        if not count:
            vox = np.argwhere(atlas_data == label)
            inside = 0
            if len(vox):
                ras = nib.affines.apply_affine(atlas.affine, vox)
                for xyz in ras:
                    lps = (-xyz[0], -xyz[1], xyz[2])
                    mapped = inverse.TransformPoint(tuple(map(float, lps)))
                    v = nib.affines.apply_affine(
                        np.linalg.inv(img.affine), [-mapped[0], -mapped[1], mapped[2]]
                    )
                    inside += int(np.all(v >= -0.5) and np.all(v < np.array(img.shape[:3]) - 0.5))
            entry.update(
                atlas_voxel_centres_in_fov=inside,
                atlas_voxel_centres_total=len(vox),
                cause="outside_transformed_fov"
                if inside == 0 and len(vox)
                else "registration_or_sampling_unresolved",
            )
        coverage.append(entry)
    status = (
        "FAILED"
        if not header["affine_valid"] or not grid or not transform_match
        else "REQUIRES_VISUAL_REVIEW"
    )
    return {
        "status": status,
        "header": header,
        "grid_matches": bool(grid),
        "transform_reproduces_labels": transform_match,
        "coverage": coverage,
        "anatomical_validation": "Independent visual review required",
        "distortion_correction": "unavailable_no_verified_fieldmap",
    }


def overlay(img, labels, path):
    from PIL import Image, ImageDraw

    mean = img.get_fdata(dtype=np.float32).mean(axis=3)
    panels = []
    for z in (img.shape[2] // 4, img.shape[2] // 2, 3 * img.shape[2] // 4):
        sl = mean[:, :, z].T
        lo, hi = np.percentile(sl, [2, 98])
        gray = np.uint8(np.clip((sl - lo) / max(hi - lo, 1e-6), 0, 1) * 255)
        rgb = np.stack([gray] * 3, axis=-1)
        lab = labels[:, :, z].T
        edge = (lab > 0) & ((lab != np.roll(lab, 1, axis=0)) | (lab != np.roll(lab, 1, axis=1)))
        rgb[edge] = [255, 175, 40]
        panel = Image.fromarray(rgb).resize((256, 256))
        ImageDraw.Draw(panel).text((5, 5), f"Slice {z}", fill="white")
        panels.append(panel)
    out = Image.new("RGB", (768, 256))
    for i, p in enumerate(panels):
        out.paste(p, (i * 256, 0))
    out.save(path)


def eeg_quality(path, threshold=150e-6):
    import mne

    raw = mne.io.read_raw_edf(str(path), preload=True, verbose="ERROR")
    picks = mne.pick_types(raw.info, eeg=True, exclude=[])
    data = raw.get_data(picks=picks)
    # EDF physical bounds are expressed in the per-channel physical dimension.
    with Path(path).open("rb") as f:
        header = f.read(256)
        count = int(header[252:256])
        f.read(16 * count)
        f.read(80 * count)
        unit_bytes = f.read(8 * count)
        pmin = f.read(8 * count)
        pmax = f.read(8 * count)
    scales = {"uV": 1e-6, "µV": 1e-6, "mV": 1e-3, "V": 1.0, "nV": 1e-9}
    rows = []
    for j, pick in enumerate(picks):
        unit = unit_bytes[pick * 8 : (pick + 1) * 8].decode("latin1").strip()
        scale = scales.get(unit)
        low = float(pmin[pick * 8 : (pick + 1) * 8]) * scale if scale else None
        high = float(pmax[pick * 8 : (pick + 1) * 8]) * scale if scale else None
        x = data[j]
        finite = x[np.isfinite(x)]
        clipping = (
            int(((finite <= min(low, high) + 1e-12) | (finite >= max(low, high) - 1e-12)).sum())
            if scale
            else None
        )
        rows.append(
            {
                "channel": raw.ch_names[pick],
                "type": raw.get_channel_types(picks=[pick])[0],
                "unit": "V",
                "bad_source": raw.ch_names[pick] in raw.info["bads"],
                "missing_samples": int((~np.isfinite(x)).sum()),
                "flatline": bool(finite.size and finite.std() < 1e-8),
                "high_amplitude_samples": int((np.abs(finite) > threshold).sum()),
                "clipped_samples": clipping,
                "std_volts": float(finite.std()) if finite.size else None,
            }
        )
    return {
        "sampling_frequency": float(raw.info["sfreq"]),
        "channel_count": len(rows),
        "channels": rows,
        "positions_available": raw.get_montage() is not None,
        "amplitude_threshold_volts": threshold,
        "clipping_definition": "Samples at EDF physical extrema, when units are recognised",
    }


def validate_observation(oid, motion=True):
    store = ObservationStore()
    obs = store.get("observations", oid)
    if not obs:
        raise ValueError("Real observation not found")
    if obs.get("provenance", {}).get("parent_observation_id"):
        raise ValueError("Validate the original observation; this artifact is already a QC derivative")
    for source in obs["source_files"]:
        if digest(Path(source["path"])) != source["sha256"]:
            raise ValueError("Source checksum changed")
    long = LongStore(store.root)
    qid = "qc-" + hash_value([oid, obs["checksum"], QC_VERSION, motion])[:20]
    existing = long.get_doc("observation_lineage", qid)
    if existing:
        return existing
    out = store.root / "quality_reports" / qid
    out.mkdir(parents=True, exist_ok=True)
    parent = store.artifacts / oid
    if obs["modality"] == "EEG":
        report = {"eeg": eeg_quality(obs["source_files"][0]["path"]), "status": "PASSED_WITH_WARNINGS"}
        child = None
    else:
        img = nib.load(obs["source_files"][0]["path"])
        spatial = spatial_report(img, obs, parent, store.root)
        labels = np.asarray(nib.load(str(parent / "aligned_labels.nii.gz")).dataobj)
        overlay(img, labels, out / "overlay.png")
        raw = img.get_fdata(dtype=np.float32)
        mask = raw[..., 0] > np.percentile(raw[..., 0], 55)
        corrected, motion_params, fd, mask = motion_correct(img) if motion else (raw, None, None, mask)
        dv = dvars(corrected, mask)
        raw_dv = dvars(raw, mask)
        np.save(out / "dvars.npy", dv)
        np.save(out / "raw_dvars.npy", raw_dv)
        if motion:
            np.save(out / "motion.npy", motion_params)
            np.save(out / "fd.npy", fd)
        censored = np.flatnonzero(fd > 0.5).tolist() if motion else []
        report = {
            "spatial": spatial,
            "status": spatial["status"],
            "motion": "rigid_realigned" if motion else "skipped",
            "distortion": "unavailable_no_verified_fieldmap",
            "reference": "first volume",
            "fd_radius_mm": 50,
            "fd_threshold_mm": 0.5,
            "censored_indices": censored,
            "mean_fd_mm": float(fd.mean()) if motion else None,
            "mean_dvars": float(dv.mean()),
            "raw_mean_dvars": float(raw_dv.mean()),
            "outlier_indices": np.flatnonzero(
                dv > np.median(dv) + 3 * np.median(np.abs(dv - np.median(dv)))
            ).tolist(),
        }
        child = None
        if motion and spatial["status"] != "FAILED":
            from nilearn.maskers import NiftiLabelsMasker

            child = "obs-" + hash_value([oid, qid, "rigid"])[:20]
            dest = store.artifacts / child
            dest.mkdir(exist_ok=True)
            for name in ("aligned_labels.nii.gz", "epi_to_mni.h5"):
                shutil.copy2(parent / name, dest / name)
            corrected_img = nib.Nifti1Image(corrected, img.affine, img.header)
            nib.save(corrected_img, dest / "realigned_bold.nii.gz")
            masker = NiftiLabelsMasker(
                labels_img=nib.Nifti1Image(labels, img.affine),
                resampling_target=None,
                standardize=False,
                reports=False,
            )
            extracted = masker.fit_transform(corrected_img)
            lookup = {
                int(v): int(k) for k, v in masker.region_ids_.items() if isinstance(k, (int, np.integer))
            }
            values = np.full((img.shape[3], len(obs["region_ids"])), np.nan, dtype=np.float32)
            for col, rid in enumerate(obs["region_ids"]):
                label = int(rid.split("-")[-1])
                if label in lookup:
                    values[:, col] = extracted[:, lookup[label]]
            status = np.full(img.shape[3], "valid", dtype="U24")
            status[censored] = "censored"
            valid = np.isfinite(values)
            valid[censored, :] = False
            values[~valid] = np.nan
            save_arrays(dest, values, np.arange(img.shape[3]) * obs["repetition_time"], status, valid)
            np.save(dest / "fd.npy", fd)
            np.save(dest / "dvars.npy", dv)
            np.save(dest / "motion.npy", motion_params)
            from copy import deepcopy

            derivative = deepcopy(obs)
            region_quality = []
            for col, rid in enumerate(obs["region_ids"]):
                x = values[valid[:, col], col]
                mean = float(x.mean()) if x.size else None
                sd = float(x.std(ddof=1)) if x.size > 1 else None
                region_quality.append(
                    {
                        "region_id": rid,
                        "voxels": int((labels == int(rid.split("-")[-1])).sum()),
                        "valid_frames": int(x.size),
                        "mean": mean,
                        "std": sd,
                        "tsnr": mean / sd if sd else None,
                    }
                )
            derivative.update(
                observation_id=child,
                storage_location=child,
                created_at=now(),
                preprocessing_status="rigid_realigned_spatial_review_required",
                processing_configuration={
                    "pipeline": QC_VERSION,
                    "motion": "rigid_first_volume",
                    "fd_threshold_mm": 0.5,
                    "rotation_radius_mm": 50,
                },
                missingness_summary={"censored_indices": censored, "invalid_cells": int((~valid).sum())},
                quality_metrics={
                    **obs["quality_metrics"],
                    "fd_available": True,
                    "mean_fd": float(fd.mean()),
                    "regions": region_quality,
                    "censored_frames": len(censored),
                    "valid_frames": int(len(status) - len(censored)),
                    "mean_dvars": float(dv.mean()),
                },
            )
            derivative["provenance"] = {
                **obs["provenance"],
                "parent_observation_id": oid,
                "qc_report_id": qid,
                "file_checksums": artifact_files(dest),
                "processing_steps": obs["provenance"]["processing_steps"]
                + ["rigid volume realignment", "regional re-extraction", "FD censoring"],
            }
            derivative["checksum"] = hash_value(derivative["provenance"]["file_checksums"])
            store.put("observations", child, derivative)
            long.put_doc(
                "observation_lineage",
                child,
                {
                    "observation_id": child,
                    "parent_observation_id": oid,
                    "source_artifact_ids": [s["sha256"] for s in obs["source_files"]],
                    "qc_report_id": qid,
                    "origin": "DERIVED",
                    "pipeline_version": QC_VERSION,
                    "configuration": derivative["processing_configuration"],
                    "checksum": derivative["checksum"],
                    "status": derivative["preprocessing_status"],
                    "created_at": derivative["created_at"],
                },
                True,
            )
    report.update(
        qc_id=qid,
        observation_id=oid,
        child_observation_id=child,
        version=QC_VERSION,
        created_at=now(),
        source_checksum=obs["checksum"],
    )
    (out / "report.json").write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")
    record = {
        "observation_id": qid,
        "parent_observation_id": oid,
        "origin": "DERIVED",
        "pipeline_version": QC_VERSION,
        "report": report,
        "checksum": digest(out / "report.json"),
        "created_at": report["created_at"],
    }
    long.put_doc("observation_lineage", qid, record, True)
    return record
