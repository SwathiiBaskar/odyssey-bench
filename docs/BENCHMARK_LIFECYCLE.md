# Benchmark lifecycle

Create a benchmark run with families, root seed, trials per family, difficulty, split and registered agent IDs. The runner assigns deterministic family/trial seeds, stores each trial before work, generates a public scenario, launches the existing investigator runtime, waits for a terminal run, stores manifest and trajectory, evaluates after freeze, and advances a durable trial index. Completion stores an aggregate report. Failure stores a traceback and leaves the run FAILED or PARTIAL. Cancellation prevents the next trial from starting. Startup recovery marks interrupted RUNNING records PAUSED; `/resume` continues at the next durable index.

The implementation uses one sequential worker. Multiple agent IDs, if registered later, are run on the same generated scenario per trial. Dataset, package or runtime variability remains visible in manifests and limitations.
