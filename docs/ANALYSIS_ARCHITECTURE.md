# Scientific analysis design

The analysis service reads observation arrays and their metadata. It never loads simulator truth. A run is identified by source checksums, configuration, method version and software versions. Numerical results live in versioned NumPy archives. SQLite stores run metadata and provenance.

Regional BOLD processing preserves censor masks and separates task fits from residuals. EEG processing operates in sensor space. Correlation and spectral dependence describe functional association. A regularised autoregressive model describes directed prediction under its assumptions. Structural connectivity requires diffusion evidence and is unavailable for the real recordings here. The existing simulator inspection view remains separate.

Synthetic regional reconstruction uses a linear Gaussian filter and smoother with an explicitly assumed transition and measurement model. Real BOLD has no identified haemodynamic model here. Real EEG has no validated source model. Neither receives a neural-state reconstruction.

The service reports insufficient data, missing observations, quality warnings and uncertainty components. It retains original indices and never fills absent regions with zeros. Analysis runs are cached only for matching inputs, settings and software versions.
