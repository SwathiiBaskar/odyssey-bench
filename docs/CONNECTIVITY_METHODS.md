# Connectivity methods

## Structural

Anatomical connections require validated diffusion or other structural evidence. No usable diffusion recording was found in the local source tree. The structural contract reports NOT_ESTIMABLE for real observations. Synthetic structural truth is available through the existing privileged simulator inspection views. Analysis never converts functional weights into anatomy or reads simulator truth.

## Functional

Regional Pearson correlation uses pairwise finite samples and requires at least ten observations. Spearman ranks each valid pair. Shrinkage partial correlation standardizes complete rows and uses Ledoit–Wolf precision; it requires sufficient complete rows and excludes inadequately covered columns. The negative normalized precision matrix gives off-diagonal partial correlations. Missing and self edges remain unavailable. Negative associations are retained.

EEG uses the absolute imaginary part of coherency, averaged over the selected frequency bins. Cross spectra and powers are estimated from non-overlapping Hann-windowed segments. A pair needs at least three valid segments. This measure reduces sensitivity to instantaneous mixing and retains other reference and volume-conduction effects. The absolute value discards phase direction. Sensor edges do not identify anatomical regions.

Optional windows retain sample indices. Task, motion, filtering and temporal dependence affect estimates. Functional edges describe statistical dependence.

## Effective

The regional ridge VAR predicts standardized observations from their lagged values. Candidate lags are selected by chronological 75/25 holdout mean squared error, subject to minimum complete sample counts and a 32-node limit. Ridge penalizes lag coefficients and leaves the intercept unpenalized. The displayed edge is the sum of standardized lag coefficients, with target rows and source columns. Self terms remain in the fitted model and are omitted from the graph.

The companion-matrix spectral radius measures stability. The report includes held-out error, residual RMSE and bootstrap stability. The result is exploratory directed prediction. Haemodynamic delay, omitted variables and low sampling rates prevent a biological causal interpretation. EEG VAR is unavailable in this increment.

Network summaries report finite edge count and positive and negative strength. Directed summaries include incoming and outgoing measures. Missing edges are excluded. Graphs are kept separate by type.

References include Ledoit and Wolf, 2004, “A well-conditioned estimator for large-dimensional covariance matrices” and Nolte et al., 2004, “Identifying true brain interaction from EEG data using the imaginary part of coherency.”
