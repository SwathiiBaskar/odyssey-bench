# Signal processing

The source observation is immutable. Each analysis stores original and processed arrays, task fits and residuals where applicable, with the exact input checksum, configuration and software versions. Invalid samples remain missing. Time indices retain their original meaning.

## Regional BOLD

The selected input may already contain realignment and censoring. The analysis never repeats spatial registration. It fits an intercept, optional linear trend, available six-column motion regressors and optional task regressors by ordinary least squares per parcel. BIDS onset and duration boxes are convolved with a sampled double-gamma haemodynamic response. The task fit is retained separately from the full residual. Residuals optionally pass through a second-order Butterworth filter on each contiguous valid segment and can be standardized per parcel. Short segments remain missing when filtering cannot be performed. Cutoffs must be below the TR-derived Nyquist frequency.

The real arithmetic recording is task fMRI. Residual connectivity depends on the assumed haemodynamic response and nuisance model and cannot be interpreted as resting-state connectivity. If events or motion are unavailable, warnings identify the omitted regressors. Source spatial QC, voxel counts and review status are carried forward. Quality timelines distinguish source voxel DVARS from regional RMS change and show finite coverage and original frame status. Regional temporal SNR is the raw regional mean divided by its standard deviation.

## EEG

MNE IIR filters operate on contiguous sensor segments. Optional average reference, notch, bandpass, linear detrending and anti-aliased downsampling are recorded. Cutoffs must respect Nyquist. The default does not assume a line frequency. Resampling with missing samples is refused. Welch spectra and band powers are estimated on contiguous segments. Quality includes coverage, flatness, high-amplitude counts, line-power fractions and baseline slope. Existing source QC reports contribute channel type, bad-channel and physical-bound clipping counts when available. The 150 µV threshold is a descriptive flag, not a calibrated saturation limit.

The source lacks validated electrode positions and a forward model. All outputs remain in sensor space. Synthetic EEG uses uncalibrated ticks and supports time-domain analysis only. No Hz filtering or spectral interpretation is applied to it.

See the source QC documents for image geometry, registration review and acquisition limitations.
