"""Explicit affine registration from the CBIG FSL template to native BOLD."""
from pathlib import Path
import numpy as np
import SimpleITK as sitk

REGISTRATION_PARAMETERS = {
    "metric":"Mattes mutual information","histogram_bins":32,
    "sampling":"regular","sampling_fraction":0.25,"sampling_seed":42,
    "optimizer":"regular step gradient descent","learning_rate":2.0,
    "minimum_step":0.01,"iterations":100,"gradient_tolerance":1e-6,
    "shrink_factors":[4,2,1],"smoothing_sigmas_mm":[2,1,0],
    "threads":2,"image_interpolation":"linear","label_interpolation":"nearest"
}

def as_sitk(data, affine):
    affine = np.asarray(affine, dtype=float)
    ras_to_lps = np.diag([-1., -1., 1.])
    linear = ras_to_lps @ affine[:3,:3]
    spacing = np.linalg.norm(linear, axis=0)
    if not np.isfinite(affine).all() or np.any(spacing <= 0):
        raise ValueError("Invalid image affine")
    direction = linear / spacing
    if not np.allclose(direction.T @ direction, np.eye(3), atol=1e-3):
        raise ValueError("Sheared affine requires explicit resampling before registration")
    image = sitk.GetImageFromArray(np.asarray(data, dtype=np.float32).transpose(2,1,0))
    image.SetSpacing(tuple(spacing))
    image.SetDirection(tuple(direction.ravel()))
    image.SetOrigin(tuple(ras_to_lps @ affine[:3,3]))
    return image

def register(fixed, moving, initial, mask=None):
    method = sitk.ImageRegistrationMethod()
    method.SetMetricAsMattesMutualInformation(numberOfHistogramBins=32)
    method.SetMetricSamplingStrategy(method.REGULAR)
    method.SetMetricSamplingPercentage(0.25, 42)
    if mask is not None:
        method.SetMetricFixedMask(sitk.Cast(mask, sitk.sitkUInt8))
    method.SetInterpolator(sitk.sitkLinear)
    method.SetOptimizerAsRegularStepGradientDescent(
        learningRate=2.0, minStep=0.01, numberOfIterations=100, gradientMagnitudeTolerance=1e-6)
    method.SetOptimizerScalesFromPhysicalShift()
    method.SetShrinkFactorsPerLevel([4,2,1])
    method.SetSmoothingSigmasPerLevel([2,1,0])
    method.SmoothingSigmasAreSpecifiedInPhysicalUnitsOn()
    method.SetInitialTransform(initial, inPlace=False)
    result = method.Execute(fixed, moving)
    metric = float(method.GetMetricValue())
    if not np.isfinite(metric):
        raise ValueError("Registration metric is not finite")
    return result, {"metric":metric,"stop":method.GetOptimizerStopConditionDescription()}

def align_raw(bold, t1_path: Path, atlas_path: Path, template_path: Path, out: Path):
    sitk.ProcessObject.SetGlobalDefaultNumberOfThreads(2)
    mean = np.zeros(bold.shape[:3], dtype=np.float64)
    for i in range(bold.shape[3]):
        mean += np.asarray(bold.dataobj[...,i], dtype=np.float64)
    mean /= bold.shape[3]
    if not np.isfinite(mean).all() or np.std(mean) == 0:
        raise ValueError("Invalid mean BOLD image")
    epi = as_sitk(mean, bold.affine)
    t1 = sitk.ReadImage(str(t1_path), sitk.sitkFloat32)
    template = sitk.ReadImage(str(template_path), sitk.sitkFloat32)
    atlas = sitk.ReadImage(str(atlas_path), sitk.sitkUInt16)
    fixed = sitk.Shrink(template, [2,2,2])
    moving = sitk.Shrink(t1, [2,2,2])
    rigid = sitk.CenteredTransformInitializer(fixed, moving, sitk.Euler3DTransform(),
        sitk.CenteredTransformInitializerFilter.GEOMETRY)
    rigid_tx, rigid_q = register(fixed, moving, rigid, fixed > 0)
    # Execute returns a composite; copy its linear part into an affine initializer.
    rigid_euler = sitk.Euler3DTransform(rigid_tx.GetBackTransform())
    affine = sitk.AffineTransform(3)
    affine.SetCenter(rigid_euler.GetCenter())
    affine.SetMatrix(rigid_euler.GetMatrix())
    affine.SetTranslation(rigid_euler.GetTranslation())
    mni_to_t1, affine_q = register(fixed, moving, affine, fixed > 0)
    affine_tx = sitk.AffineTransform(mni_to_t1.GetBackTransform())
    determinant = float(np.linalg.det(np.array(affine_tx.GetMatrix()).reshape(3,3)))
    if not 0.5 <= determinant <= 2.0:
        raise ValueError(f"Implausible affine determinant {determinant:.3f}")
    template_in_t1 = sitk.Resample(template, t1, mni_to_t1.GetInverse(), sitk.sitkLinear, 0)
    t1_mask = sitk.Cast(template_in_t1 > 0, sitk.sitkUInt8)
    init = sitk.CenteredTransformInitializer(t1, epi, sitk.Euler3DTransform(),
        sitk.CenteredTransformInitializerFilter.GEOMETRY)
    t1_to_epi, epi_q = register(sitk.Shrink(t1,[2,2,2]), epi, init,
        sitk.Shrink(t1_mask,[2,2,2]))
    mni_to_epi = sitk.CompositeTransform(3)
    mni_to_epi.AddTransform(t1_to_epi.GetBackTransform())
    mni_to_epi.AddTransform(mni_to_t1.GetBackTransform())
    epi_to_mni = mni_to_epi.GetInverse()
    labels = sitk.Resample(atlas, epi, epi_to_mni, sitk.sitkNearestNeighbor, 0, sitk.sitkUInt16)
    sitk.WriteImage(labels, str(out/"aligned_labels.nii.gz"))
    sitk.WriteTransform(epi_to_mni, str(out/"epi_to_mni.h5"))
    return {"method":"rigid+affine MNI-to-T1; rigid T1-to-mean-BOLD",
        "parameters":REGISTRATION_PARAMETERS,
        "template":"CBIG FSL5.0.8 MNI152 T1 1mm brain",
        "interpolation":"nearest", "affine_determinant":determinant,
        "registration_metrics":{"rigid":rigid_q,"affine":affine_q,"epi":epi_q},
        "review_status":"visual_review_required",
        "limitations":["No distortion correction", "Affine registration only", "No motion correction"]}
