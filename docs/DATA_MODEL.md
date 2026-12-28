# Data model

Pydantic models define datasets, cohorts, participants, sessions, regions, observations and world configurations. Origins distinguish REAL_SOURCE, SYNTHETIC, DERIVED and SIMULATED_OBSERVATION.

A real participant ID combines dataset ID and original BIDS participant ID. Sessions refer to their owning participant. An unlabelled session represents files without a BIDS session entity and does not establish an acquisition date.

A region retains its atlas label index, network, hemisphere, centroid space and source reference. Parent IDs identify navigation groups derived from atlas labels.

World manifests store configuration, generator version, seeds, participant records and spectral radii. Arrays live in separate compressed NPZ archives. Matrix rows are targets and columns are sources for directed dynamics. Activity arrays are region by time.

Observation is a forward-compatible contract. No simulated acquisition or agent observation implementation is included. Imported file references carry acquisition sidecar values and source paths.

