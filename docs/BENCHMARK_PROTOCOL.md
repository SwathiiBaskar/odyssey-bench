# Benchmark protocol

Scenario families: clean baseline, biological change, acquisition confound, combined change, noise/missingness, participant dropout, corrupted observation, intervention/control, ambiguous, resource constrained, runtime failure, and evidence dependence. Each generated scenario has a deterministic configuration identity and development, validation, or held-out split. Difficulty affects generator parameters and seed derivation.

Benchmark runs persist each trial before execution, execute only registered agents, then freeze and score each terminal investigation. Trial records link scenario, agent version, investigation, evaluator result, manifest, and trajectory. Restart recovery marks an interrupted benchmark PAUSED and preserves its next durable index for resume. Aggregates show n, mean, median, sample standard deviation and deterministic bootstrap 95% intervals only for n >= 10. No cross-agent causal interpretation is made from unmatched or missing trials.

Environment replay compares deterministic simulator output. Investigation replay starts a new investigation with the saved objective and is a new trajectory. External package, hardware, OS and library differences may prevent bitwise equivalence.
