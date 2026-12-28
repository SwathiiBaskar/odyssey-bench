# Latent-state reconstruction

For supported synthetic regional observations, the model is

    x[t+1] = a I x[t] + w[t],    w ~ N(0, q I)
    y[t] = H[t] x[t] + b[t] + v[t],    v ~ N(0, r I)

H and b are the documented simulated gain and offset, including acquisition drift and recorded changes. The transition scalar, process variance and measurement variance are user-configurable assumptions. No simulator transition matrix or latent activity is read by the estimator. The filter uses available measurements at each step and predicts across gaps. The Rauch–Tung–Striebel backward pass produces smoothed states and conditional covariance. Prediction covariance, innovations and reconstruction residuals are saved alongside filtered states. Covariance eigenvalues are checked and reported.

The state interval shown in the dashboard is the Gaussian marginal mean ± 1.96 posterior standard deviations. It is conditional on the chosen model and noise assumptions. Model mismatch and uncertain gain are outside this interval. The simulator uses richer dynamics than the assumed scalar transition, so the result is exploratory.

Real BOLD lacks an identified haemodynamic observation model here. Filtered BOLD remains BOLD. Real EEG lacks a validated source model and remains in sensor space. Neither is assigned reconstructed regional neural activity.

Method references include Kalman, 1960, “A New Approach to Linear Filtering and Prediction Problems” and Rauch, Tung and Striebel, 1965, “Maximum likelihood estimates of linear dynamic systems.”
