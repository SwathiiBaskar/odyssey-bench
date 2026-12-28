# Agent security and permissions

The gateway accepts registered tool identifiers and strict typed arguments. The reference investigator has OBSERVATION_ACCESS only. No tool accepts a filesystem path, URL, shell command, arbitrary function or simulator archive reference.

The catalog projects permitted fields from observation and import records. Synthetic records retain their synthetic origin. Simulator ground truth, seeds, configuration details and unobserved events are excluded. Legacy simulator records without an agent-facing session contract are excluded. The observation loader verifies artifact checksums and reads permitted observation files.

The platform maintains an elapsed-session projection containing identifiers, observed availability and observation references. Its migration selects only public session fields from the current snapshot. The gateway never reads simulator snapshots or world configuration. Reference scenario provisioning runs separately in the application when explicitly requested.

Graph queries allow only scientific observation and knowledge types. Provenance traversal projects node identifiers, types and statuses and removes paths through disallowed node types. Simulator events and intervention nodes are denied. The platform graph synchronization service can inspect administrative metadata internally; its raw records are never returned through the gateway.

This is an in-process capability boundary for the deterministic policy. It is not an operating-system sandbox for untrusted Python plugins. The existing administrative API remains separate and should be protected before deployment beyond a trusted local environment.

