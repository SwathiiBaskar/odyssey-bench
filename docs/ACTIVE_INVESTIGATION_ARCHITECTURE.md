# Active Investigation Architecture

The active service lives beside the existing investigator and consumes its persisted investigation ID and Increment 7 hypothesis-set ID. It does not create a second investigator or a new signal-processing stack.

Flow: persisted hypothesis set → candidate generation → feasibility and resource checks → pre-execution qualitative predictions → deterministic ranking → budget reservation → existing longitudinal simulator → persisted observations → existing analysis service → evidence graph synchronization → existing reasoning service → next round or stopping decision.

`active_contracts.py` defines request and budget shapes. `active_investigation.py` implements candidate generation, utility, reservations, execution and outcome persistence. `active_routes.py` exposes the operations. The UI in `ActiveInvestigationLab.tsx` reads these records and requires a user action to execute a selected candidate.

The environment returns actual data. Candidate predictions are saved before execution. Each execution links its experiment, reservation, actual outcome and observation identifiers. Analysis outputs are stored by the existing analysis service and evidence is synchronized through the existing graph.

The active layer is restricted to synthetic fMRI schedule observations and bounded regional input interventions supported by the current simulator. Real source observations can inform hypotheses, but they are not intervention targets.
