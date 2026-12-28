# Longitudinal model

Increment 1 worlds remain readable and unchanged. The opt-in longitudinal generator uses the existing atlas and world registry. Simulation time is an integer tick. Sessions occupy consecutive intervals of `time_steps` ticks. The clock denotes the next tick to execute. A completed session ends at its interval boundary.

Each participant has a seeded structural matrix, directed transition matrix, baseline state, process-noise scale, measurement variability and intervention sensitivity. Structural edges remain fixed. The transition matrix evolves by small seeded session perturbations and explicit biological events. Each updated matrix is scaled when its spectral radius exceeds 0.85. Activity follows x(t+1) = A(t)x(t) + B u(t) + epsilon(t). Session initial states carry forward from the preceding session. A missing acquisition does not erase latent dynamics.

Simulated BOLD and EEG observations are simplified measurement models in arbitrary units. BOLD samples regional state at a configured interval. EEG uses a fixed seeded linear sensor projection. Gain, baseline, drift and measurement noise affect observations only. These are teaching and benchmark abstractions without clinical interpretation.

The clock, schedule and configuration are persisted. Replay derives independent random streams from the root seed, stream name and participant/session identifiers. Snapshot hashes cover scientific arrays and event outcomes. Wall-clock timestamps are excluded.
