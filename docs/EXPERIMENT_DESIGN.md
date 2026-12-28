# Experiment Design

Candidates are derived from the selected persisted hypothesis set and a real synthetic world record. Each stores the investigation and set IDs, hypotheses, target scope, modality, configuration, predicted outcomes, feasibility, resource requirements, risk index, information-value representation, decision utility and rationale.

Current executable designs are (1) advance the existing world to a scheduled synthetic fMRI observation and (2) a bounded regional input intervention evaluated through baseline, active and control branches. Acquisition configuration search, synthetic EEG acquisition and preprocessing-comparison experiments are not currently supported by this active layer.

Predictions are qualitative signatures generated from hypothesis type and experiment type before execution. No predicted signature is copied into actual results. Actual observations are read from the simulator's persisted observation store and analyzed with the existing pipeline. Qualitative predictions are marked `NOT_SCOREABLE` for numeric calibration because there is no calibrated forecast distribution.

Feasibility checks include world presence, valid atlas regions, participants, session schedule for acquisitions and allocated resources. Unsupported or out-of-scope actions are not executable. Risk is an explicit synthetic-only index and is not a clinical risk estimate.
