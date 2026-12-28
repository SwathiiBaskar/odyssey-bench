from .models import Dataset

CATALOGUE = [
    Dataset(dataset_id="ds002422", dataset_name="fMRI: resting state and arithmetic task",
        source_repository="OpenNeuro", accession_id="ds002422", version="1.1.0",
        doi="10.18112/openneuro.ds002422.v1.1.0", licence="CC0",
        citation="Panikratova et al. (2020), OpenNeuro ds002422 v1.1.0",
        modalities=["T1w","BOLD","fieldmap"], participant_count=46, session_count=1,
        source_uri="https://openneuro.org/datasets/ds002422",
        metadata={"selection":"Initial reference catalogue; local files not yet imported."}),
    Dataset(dataset_id="ds009221", dataset_name="Resting State MRI Dataset",
        source_repository="OpenNeuro", accession_id="ds009221", version="1.0.0",
        doi="10.18112/openneuro.ds009221.v1.0.0", licence="CC0",
        citation="Sneddon et al. (2026), OpenNeuro ds009221 v1.0.0",
        modalities=["MRI"], participant_count=39, session_count=2,
        source_uri="https://openneuro.org/datasets/ds009221",
        metadata={"selection":"Repeated-session candidate; file-level validation pending."}),
    Dataset(dataset_id="eegmmidb", dataset_name="EEG Motor Movement/Imagery Dataset",
        source_repository="PhysioNet", accession_id="eegmmidb", version="1.0.0",
        doi="10.13026/C28G6P", licence="ODC Attribution 1.0",
        citation="Schalk et al., PhysioNet EEG Motor Movement/Imagery Dataset v1.0.0",
        modalities=["EEG"], source_uri="https://physionet.org/content/eegmmidb/1.0.0/",
        metadata={"selection":"Separate EEG source; no shared participant identities."}),
]

def list_datasets() -> list[Dataset]:
    return [d.model_copy(deep=True) for d in CATALOGUE]

