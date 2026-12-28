# Quality and uncertainty

Coverage is the count of atlas-label voxels on the aligned BOLD grid. A parcel with no voxels is missing. A frame is missing when a represented parcel contains nonfinite source data. The validity mask and frame status are stored separately. Censoring uses available framewise displacement in millimetres and the configured threshold. When no confounds are available, FD is reported as unavailable.

Regional mean and sample standard deviation describe retained signal values. Temporal SNR is mean divided by sample standard deviation when defined and when signals are not standardised. It is descriptive and depends on preprocessing. It does not quantify neural measurement error. Coverage and frame fractions describe observed missingness. No calibrated confidence interval or model uncertainty is available.

The registration metric and optimiser stop messages are recorded with spatial review status. A finite metric does not certify anatomical accuracy. Review the saved alignment before scientific use. No unsupported confidence score is assigned.

EEG quality reports per-channel standard deviation, source bad-channel flags, flat signals and missing samples. These measures are descriptive. Sensor-space channels are not atlas parcels.
