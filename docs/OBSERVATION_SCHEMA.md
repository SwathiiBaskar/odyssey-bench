# Observation schema

Version 2.0.0 extends the existing SQLite store. Acquisitions identify a source recording and its BIDS entities. Observations identify a derived artifact, configuration, source checksums, quality, missingness, uncertainty descriptors and processing provenance. IDs are deterministic from source identity, configuration, atlas hashes and schema version. EEG has channel IDs and sampling frequency. fMRI has atlas region IDs and repetition time where uniform.

Arrays live under `data/observations/<observation_id>/`. Signal values use `signal.npy` in time-by-region or time-by-channel order. `time.npy` is in seconds, `valid.npy` is a Boolean cell mask, and `frame_status.npy` records frame status. fMRI also stores `fd.npy`, aligned labels and a transform. Missing cells use NaN on disk and null in JSON. Column order follows the artifact identifier list. Raw files are never modified.

The API provides acquisition lists and details, processing jobs, observation metadata, quality, coverage, missingness, confounds, uncertainty and provenance. The timeseries endpoint accepts columns, start, stop and stride. Stop is exclusive. Requests are limited to 64 columns and 2,000 returned samples. Large arrays are read using memory mapping.

Real source observations and derived measurements are separate from synthetic observations and hidden simulator ground truth. The general observation routes never return simulator ground truth.
