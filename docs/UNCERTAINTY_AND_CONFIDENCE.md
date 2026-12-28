# Uncertainty and confidence

The service reports evidence direction, measurement quality, sampling and estimation uncertainty, model limitations, source dependence, scope and causal uncertainty separately. No default posterior or calibrated confidence is produced.

An optional `POST /api/reasoning/bayesian-estimates` accepts a scoped directional estimate, a normal likelihood approximation, an explicit prior mean and standard deviation, a sensitivity prior standard deviation and acknowledgement of the assumptions. It requires a usable current estimate with a finite positive bootstrap standard error away from the parameter boundary.

For estimate x with standard error s and prior N(m, t²), the posterior variance is 1/(1/t² + 1/s²) and the mean is variance × (m/t² + x/s²). The sensitivity calculation repeats the update with the alternative prior scale. The reported probability concerns a positive parameter under this model, not hypothesis truth. The normal approximation, fixed standard error and exploratory selection may be inadequate. Calibration is unavailable.

## Information value limits

Bayesian EIG requires hypothesis priors and experiment outcome likelihoods. These are unavailable for the active candidate model, so numerical EIG is null. Candidate separation is displayed as a bounded heuristic discrimination index.
