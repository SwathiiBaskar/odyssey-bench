# Data sources

## Selection

[OpenNeuro ds002422](https://openneuro.org/datasets/ds002422/) v1.1.0 is the initial catalogue reference. Its public catalogue lists 46 participants, one session, T1w, BOLD and fieldmaps, and CC0. The [snapshot file view](https://openneuro.org/datasets/ds002422/versions/1.1.0) reports approximately 5.65 GB. It is suitable for structural and functional metadata exploration. It cannot establish repeated-session change.

[OpenNeuro ds009221](https://openneuro.org/datasets/ds009221/versions/1.0.0) lists 39 participants and two sessions where applicable, T1w and resting-state functional MRI, CC0, 315 files and about 5.98 GB. The public snapshot shows subject directories and a BIDS validation result with 627 warnings. Individual acquisition sidecars, session coverage and recording contents were not independently validated here. It remains a repeated-session candidate pending local inspection.

[PhysioNet EEG Motor Movement/Imagery](https://physionet.org/content/eegmmidb/1.0.0/) v1.0.0 provides 64-channel EEG at 160 Hz and uses the Open Data Commons Attribution licence. The site reports 3.4 GB uncompressed. Its native EDF layout is separate from OpenNeuro BIDS and it does not share participants with those datasets. EEG ingestion is deferred.

Catalogue entries are metadata references. No public recording files are bundled or claimed to be downloaded. Licence and citation information must be retained when using source data.

## Selective acquisition

The [OpenNeuro CLI documentation](https://docs.openneuro.org/packages/openneuro-cli.html) describes snapshot download followed by DataLad or git-annex retrieval of annexed files. Install the OpenNeuro CLI and DataLad with git-annex according to their official instructions. The following command downloads snapshot metadata and retrieves matching recordings only. Use a destination outside this repository that does not yet exist.

```powershell
..\.venv\Scripts\python.exe -m app.cli fetch-openneuro ds002422 1.1.0 C:\datasets\ds002422 --participant sub-01 --modality BOLD
..\.venv\Scripts\python.exe -m app.cli ingest C:\datasets\ds002422 --dataset-id ds002422 --version 1.1.0
```

Run these from backend. Omit participant and modality options for metadata only. Repeat options to select more participants or modalities. The wrapper invokes the official CLI and DataLad and reports errors directly. It does not claim remote access succeeded until the commands return. For manual retrieval, use openneuro download --snapshot followed by datalad get on selected paths. Keep the snapshot version with imported metadata.

The importer scans locally available recordings, reads participants.tsv, retains source IDs and merges matching JSON sidecars from broad to specific paths. It records a SHA-256 checksum for dataset_description.json. The checksum command can verify individual files. It does not validate BIDS, retrieve remote files automatically, or load full image contents.

