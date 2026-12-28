# Event engine

Events have a stable identifier, scenario, target, schedule, priority, parameters, preconditions, status and result. The engine orders events by effective tick, priority and identifier. Conflicting writes are resolved in that order. A failed precondition is recorded and execution continues. A consequence can depend on an earlier event.

The persisted schedule and clock are replayed from the root configuration. Advancing creates an immutable snapshot. Resource charges and failure results are recorded with the session. The environment never retries automatically.

## Event types

| Category | Types |
| --- | --- |
| Biological | connectivity_change, neural_input, persistent_dynamics, temporary_perturbation, participant_change |
| Acquisition | protocol_change, tr_change, resolution_change, gain_change, noise_change, sensor_drift, channel_dropout, modality_change |
| Availability | missing_session, participant_dropout, temporary_unavailable, missing_modality, partial_acquisition |
| Integrity | corrupted_observation, truncated_recording, missing_segment, corrupted_metadata, invalid_configuration, channel_order_mismatch |
| Resources | acquisition_exhausted, storage_exhausted, processing_exhausted |
| Tools | tool_failure, timeout, partial_tool_result |
| Experiments | intervention, negative_control |

Use `POST /api/worlds/{id}/events` to schedule an event. The clock is exclusive, so an event at tick 160 executes when the clock advances past 160. Session boundaries use one-based session indices. A consequence runs at least one tick after its parent and requires successful execution. At a shared tick, lower numeric priority executes first, then event ID breaks ties. Overlapping acquisition writes apply in order and the result records earlier conflicts.

Each acquisition and processing operation charges one simulated unit per participant, session and modality. Experiments charge one unit per targeted participant. Tool failures and partial results consume tool units. Exhausted budgets prevent the affected operations. These units are scenario accounting quantities.
