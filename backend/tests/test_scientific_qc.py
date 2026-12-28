import nibabel as nib
import numpy as np
import json
import pytest
from app.models import resolved_data_dir
from app.fetch_demo import digest

from app.scientific_qc import header_report, motion_correct, dvars


def test_header_and_realign_preserve_indexing():
    x, y, z = np.indices((12, 12, 8))
    base = np.exp(-((x - 6) ** 2 + (y - 6) ** 2 + (z - 4) ** 2) / 12).astype(np.float32)
    data = np.stack([base, np.roll(base, 1, axis=0), base], axis=3)
    img = nib.Nifti1Image(data, np.diag([2.0, 2.0, 2.0, 1.0]))
    report = header_report(img)
    assert report["affine_valid"] and report["roundtrip_max_voxels"] < 1e-5
    corrected, motion, fd, mask = motion_correct(img)
    assert corrected.shape == data.shape and motion.shape == (3, 6)
    assert fd.shape == (3,) and fd[0] == 0
    np.testing.assert_array_equal(corrected[..., 0], data[..., 0])
    assert np.isfinite(dvars(corrected, mask)).all()


def test_local_qc_derivatives_preserve_indices():
    root = resolved_data_dir()
    path = root / "quality_reports" / "qc-6b5abca828e5fda0356b" / "report.json"
    if not path.exists():
        pytest.skip("No local Increment 3 BOLD validation report")
    report = json.loads(path.read_text())
    assert report["status"] == "REQUIRES_VISUAL_REVIEW"
    assert report["spatial"]["transform_reproduces_labels"]
    assert report["distortion"] == "unavailable_no_verified_fieldmap"
    folder = root / "observations" / report["child_observation_id"]
    fd = np.load(folder / "fd.npy")
    valid = np.load(folder / "valid.npy")
    assert len(fd) == valid.shape[0] == 210
    assert np.flatnonzero(fd > 0.5).tolist() == report["censored_indices"]
    assert not valid[report["censored_indices"]].any()
    assert (path.parent / "overlay.png").exists()
    assert digest(folder / "realigned_bold.nii.gz")
