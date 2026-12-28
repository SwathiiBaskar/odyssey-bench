# Predicted vs Actual Outcomes

Predictions are persisted on the candidate before execution and include hypothesis/version IDs, a qualitative signature, assumptions and uncertainty text. The current model conditions on the hypothesis type and experiment/control type. It does not produce a calibrated numeric distribution.

Actual outcomes are persisted independently after execution. Acquisition outcomes reference newly produced simulator observations. Intervention outcomes reference distinct baseline, active and control observations and the simulator comparison record. The analysis service produces derived estimates from those persisted observations; the evidence graph links the experiment outcome to observation versions and analyses.

Each qualitative prediction comparison is `NOT_SCOREABLE` with the reason that no calibrated numeric outcome model is available. Missing observations remain missing. A later calibrated forecast model can add proper scoring rules, provided its prior, likelihood, units and uncertainty are stored before execution.
