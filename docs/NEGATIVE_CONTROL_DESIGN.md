# Negative-Control Design

The existing simulator supports sham and non-target controls for the active regional intervention. A control is executed by calling the environment's intervention service, which produces separate baseline, active and control branch arrays and observation IDs under matched random streams. It is not a UI label or a copied intervention outcome.

A sham branch uses the target configuration with the simulator's sham control behavior. A non-target branch targets a distinct control region. Sequential active rounds avoid reusing the previous control type where the alternate matched control is feasible. The live history contained completed sham and non-target executions with distinct branch observation IDs.

The current `zero` control type is part of the simulator request contract but is not currently generated as an active candidate. The design does not assert that a sham or non-target comparison proves causal identification; it reports what the synthetic environment returned and retains the limitations.
