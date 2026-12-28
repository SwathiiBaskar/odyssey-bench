# Active Replanning and Stopping

After usable experiment analyses are available, the active service appends those results to the investigation scope and calls the existing Increment 7 reasoning service to create a new hypothesis set. The subsequent round generates candidates from that set and world. A round is recorded with candidate, execution and outcome references.

The stopping API checks the maximum experiment count and whether any feasible candidate remains affordable and above the configured heuristic discrimination threshold. It returns an explicit status and reason. Budget-constrained live execution stopped with two experiment units remaining and no affordable candidate meeting the threshold.

Failed executions settle a documented 10 percent reservation charge and remain in history. Startup recovery marks persisted `RUNNING` experiments interrupted and allows later replanning. The investigator checkpoint test exercised a durable checkpoint, fresh API runtime recovery, resume, report and recovery event. The local validation simulated the process interruption by preserving the database state and creating a new in-process runtime; it did not kill and restart an operating-system process.
