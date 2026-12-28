# Uncertainty model

Measurement uncertainty is described by source QC, coverage, motion and artifact flags. These measures are not calibrated probabilities. Missingness is retained independently.

Regional functional intervals use moving-block resampling with a configurable block length and seed. Spectral intervals resample non-overlapping segments. The 2.5th and 97.5th percentiles, bootstrap standard error and finite-replicate support are recorded when at least ten replicates are requested. Effective-model intervals resample lagged design rows in blocks, conditional on the selected lag. Bootstrap stability is the fraction of fitted models with spectral radius below one.

The intervals describe resampling variability under the chosen procedure. They do not guarantee coverage under nonstationarity, task effects or model misspecification. Conditional latent covariance is a separate model-based uncertainty. Changing settings and comparing persisted runs provides a sensitivity check.

No edge significance tests or p-values are produced. An interval is not a significance claim. A Benjamini–Hochberg adjustment utility is available for future valid p-values and is not applied to bootstrap support. References include Künsch, 1989, “The Jackknife and the Bootstrap for General Stationary Observations” and Benjamini and Hochberg, 1995, “Controlling the False Discovery Rate.”
