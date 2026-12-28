# Analysis limitations

- The real fMRI and EEG recordings are independent sources. Their participants and time axes are unpaired.
- BOLD spatial alignment still requires independent visual review. S100-005 is outside the transformed field of view and S100-055 remains unresolved. Distortion correction lacks verified field maps.
- The real BOLD recording has 210 volumes at TR 2.1 seconds. The reviewed processing derivative censors 47 volumes. Task modelling and missingness limit inference.
- The EEG recording has 64 channels at 160 Hz and no supplied montage positions. Sensor-space dependence can reflect common reference and volume conduction.
- No real structural estimate, neural reconstruction, causal identification or EEG source localization is provided.
- Synthetic measurement models use ticks without calibrated physical frequency. Synthetic latent estimates assume a scalar transition and fixed noise variances.
- Bootstrap intervals depend on block length, recording duration and stationarity. Sensitivity across methods and configurations needs independent review.
- The local synchronous analysis endpoint is intended for research-sized jobs. Large analyses can take time. The application is a local research prototype.
