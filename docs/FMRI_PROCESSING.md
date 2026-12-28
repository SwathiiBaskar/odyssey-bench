# fMRI processing

The demonstration uses raw OpenNeuro ds002422 v1.1.0, sub-01, task-arithm, run-01. There is no session entity in the source. The BOLD image has shape 64 × 64 × 24 × 210, voxel sizes 3 × 3 × 3.3 mm and a JSON repetition time of 2.1 s. The first stored volume is at time zero. No fMRIPrep derivatives or motion confounds were downloaded for this run.

## Spatial validation

The source is native-space BOLD. The affine and orientation are read from the NIfTI header. Image dimensions alone never establish standard space. The pipeline registers the CBIG FSL MNI152 brain template to the participant T1w using rigid then affine registration. It registers the T1w to the mean native BOLD with a rigid transform. SimpleITK uses Mattes mutual information, a three-level pyramid, and deterministic regular sampling. The inverse composed transform resamples the Schaefer label image onto the BOLD grid using nearest-neighbour interpolation. Grid, affine, label range, lookup names and affine determinant are checked.

The demonstration retains the 20 bilateral network parcels defined in Increment 1. Their original Schaefer IDs and order are preserved. Eighteen intersect the scan grid. S100-005 and S100-055 have no voxels and are represented by missing values. This is geometric coverage, not a tissue or signal-quality guarantee.

The resulting mapping requires visual review. This route does not perform motion correction, susceptibility correction, slice-timing correction or nonlinear normalization. Registration can be inaccurate, particularly near the boundaries of the limited field of view. Do not use the output for confirmatory inference without independent spatial QC and appropriate preprocessing. The saved transform and aligned labels permit inspection.

## Signal extraction

NiBabel reads the image and its timing metadata. Nilearn NiftiLabelsMasker computes the mean of each parcel. The default applies no smoothing, detrending, temporal filtering, standardisation or confound regression. Configuration can request these operations. Filtering requires uniform timing and frequencies below Nyquist. No global signal regression is applied.

For local datasets, a uniquely matched derivatives confounds TSV can supply framewise displacement and six motion regressors. Row counts and finite values are checked. Motion regression is opt-in. Frames over the configured FD threshold are marked censored. Missing or censored values remain missing in the persisted array. Temporal cleaning uses the retained sample mask.

VolumeTiming takes precedence when supplied. Otherwise the JSON RepetitionTime is used, with a header fallback only when its time units are known. Spatial units and affine are checked. Each task and run remains a separate acquisition.
