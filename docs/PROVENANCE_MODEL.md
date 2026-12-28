# Provenance model

An observation version points to its observation, acquisition configuration and recording scope. Observations point to registered source files and datasets when available. Analysis runs point to input observation versions and the recorded analysis configuration. Results and uncertainty reports point to their producing run. Evidence points to its registered source. Scientific relationships point from evidence or a claim version toward a knowledge version.

The backward trace follows technical dependencies and reverses scientific relationships. Forward trace follows reverse technical dependencies and forward scientific relationships. Paths report actual edge IDs. Version history is available separately and is not a substitute for the current version's evidence links.

The resolver checks registered references individually. Optional verify=true hashes a registered artifact when a stored checksum is available. Some source observations have no original file reference or checksum. A present graph node does not certify availability or authenticity of its source. Missing references are not synthesized.

Synthetic observations and derived estimates are explicitly classified. The graph projects acquisition and analysis settings, software versions and source world identifiers. It never opens simulator truth archives or exposes hidden dynamics or structural matrices. Full simulation reproduction settings remain in the separate simulator interface.
