# Multimodal acquisition

The selective OpenNeuro downloader retrieves ds002422 v1.1.0 from the versioned OpenNeuroDatasets GitHub tree and public OpenNeuro S3 storage. It resolves the selected participant, session, task and run from the manifest, verifies annex checksums and records SHA-256 hashes. Downloads use resumable byte ranges. The default selects sub-01 arithmetic run 01 and its T1w, JSON and events. Available versions currently contain only 1.1.0. The complete dataset is never downloaded.

Source files retain their BIDS names under `data/sources/ds002422/1.1.0/`. The source manifest is `data/demo-source-manifest.json`. Atlas resources are stored under `data/atlases/schaefer2018/`. All data directories are excluded from Git.

From the backend directory, using the project Python environment

```powershell
..\.venv\Scripts\python.exe -m app.fetch_demo --version 1.1.0 --participant sub-01 --task arithm --run 01
..\.venv\Scripts\python.exe -m app.observation_cli demo
..\.venv\Scripts\python.exe -m app.observation_cli process acq-f50906b29d2105d4bcd5
```

For another locally available BIDS dataset, use `app.observation_cli bids <root> --dataset-id <id> --version <version>`. The command prints acquisition IDs for subsequent processing. External derivatives are discovered for matching confounds where available. Raw image registration requires one matching T1w.

EEG uses a separate PhysioNet EEG Motor Movement/Imagery v1.0.0 source. Run `app.observation_cli eeg-demo` to fetch and verify S001R01.edf against the official SHA256SUMS manifest, or `app.observation_cli eeg <path-to-S001R01.edf>` for a local file. The command prints an acquisition ID for processing. MNE reads source EEG channels in volts, preserves sampling rate and channel names, and records available positions and bad flags. No additional filtering or re-referencing is applied. EDF reference information may be unavailable. EEG identities are independent of fMRI identities.

The API uses a single local worker for downloads and processing. Jobs expose queued, running, complete, failed and interrupted states. Restarted jobs are marked interrupted and can be submitted again.
