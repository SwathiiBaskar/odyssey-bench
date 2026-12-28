# Controlled interventions

The intervention endpoint schedules an input or an effective-dynamics change in a synthetic participant or cohort. Inputs last for the requested number of ticks unless persistence is selected. Persistent connectivity changes update the participant transition matrix. Temporary changes are applied to a copy during the specified interval. Stability normalization follows each change. Structural connectivity is unchanged.

For directed connectivity changes, supply `source_region_ids` as well as target `region_ids`. Matrix rows are targets and columns are sources. Omitting sources changes self-coupling.

POST an intervention to `/api/worlds/{id}/interventions` with a target ID, region IDs, onset, duration, magnitude, mechanism and persistence. The response includes a stored comparison. GET its detail through `/api/worlds/{id}/counterfactual-comparisons/{comparison_id}`. The baseline, intervention and control are independently replayed using identical seeded process and measurement streams. A sham or zero control applies no neural perturbation. A non-target control applies the same mechanism to distinct configured regions. The comparison currently displays the first participant for cohort targets and selected target-region BOLD signals. Control branches are simulated immediately and stored separately from the live event schedule.

Use `POST /api/worlds/{id}/negative-controls` to schedule a standalone control. The live intervention takes effect when the simulation advances through its onset. Comparisons are simulated outcomes in arbitrary units. Their existence does not establish a causal relationship in real observations.
