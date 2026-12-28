import csv
import hashlib
import json
import re
from pathlib import Path
from .models import Dataset, Cohort, Participant, Session, Origin

def checksum(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024*1024), b""):
            h.update(chunk)
    return h.hexdigest()

def acquisition_metadata(root: Path, path: Path) -> dict:
    """Apply matching JSON sidecars from broad to specific directories."""
    stem = path.name.split(".")[0]
    tokens = stem.split("_")
    suffix = tokens[-1]
    entities = set(tokens[:-1])
    parents = list(path.parent.relative_to(root).parents)
    directories = [root / p for p in reversed(parents)] + [path.parent]
    result = {}
    sources = []
    for directory in directories:
        candidates = []
        for sidecar in directory.glob("*.json"):
            parts = sidecar.stem.split("_")
            if parts[-1] == suffix and set(parts[:-1]).issubset(entities):
                candidates.append(sidecar)
        for sidecar in sorted(candidates, key=lambda p: (len(p.stem.split("_")), p.name)):
            result.update(json.loads(sidecar.read_text(encoding="utf-8-sig")))
            sources.append(sidecar.relative_to(root).as_posix())
    return {"values":result, "sidecars":sources}

def inspect_bids(root: Path, dataset_id: str, version: str = "unspecified") -> tuple[Dataset, Cohort, list[Participant], list[dict]]:
    root = root.resolve()
    desc = json.loads((root / "dataset_description.json").read_text(encoding="utf-8-sig"))
    if not re.fullmatch(r"[A-Za-z0-9_-]+", dataset_id):
        raise ValueError("Invalid dataset identifier")
    permitted = {}
    table = root / "participants.tsv"
    if table.exists():
        with table.open(encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f, delimiter="\t"):
                if row.get("participant_id"):
                    permitted[row["participant_id"]] = row
    files = []
    grouped = {}
    for path in sorted(root.rglob("*")):
        if any(part in {"derivatives", "sourcedata", "code"} for part in path.relative_to(root).parts):
            continue
        if not (path.is_file() or path.is_symlink()) or any(part.startswith(".") for part in path.relative_to(root).parts):
            continue
        rel = path.relative_to(root).as_posix()
        match = re.search(r"(?:^|/)(sub-[A-Za-z0-9]+)(?:/|_)", rel)
        if not match:
            continue
        sub = match.group(1)
        ses = re.search(r"(?:^|/|_)(ses-[A-Za-z0-9]+)(?:/|_)", rel)
        suffix = path.name.split(".")[0].split("_")[-1]
        if path.name.endswith((".nii", ".nii.gz", ".edf", ".fif", ".bdf")):
            modality = {"bold":"BOLD","T1w":"T1w","dwi":"DWI","eeg":"EEG","meg":"MEG"}.get(suffix,suffix)
            entry = {"path":rel,"participant":sub,"session":ses.group(1) if ses else "unlabelled",
                     "modality":modality,"size":path.stat().st_size if path.exists() else None,
                     "available":path.exists(),"origin":Origin.REAL.value,
                     "acquisition":acquisition_metadata(root,path)}
            files.append(entry)
            grouped.setdefault(sub, {}).setdefault(entry["session"], []).append(entry)
    # Include TSV participants even if recordings have not been downloaded.
    for sub in permitted:
        grouped.setdefault(sub,{})
    participants = []
    for sub, sessions in sorted(grouped.items()):
        pid = dataset_id + ":" + sub
        ss = []
        mods = set()
        for i,(ses, entries) in enumerate(sorted(sessions.items()), 1):
            mods.update(e["modality"] for e in entries)
            ss.append(Session(session_id=pid+":"+ses, participant_id=pid, session_number=i,
                acquisition_protocol=ses, origin=Origin.REAL, observations=[e["path"] for e in entries]))
        participants.append(Participant(participant_id=pid, source_participant_id=sub,
            cohort_id=dataset_id, dataset_id=dataset_id, origin=Origin.REAL, sessions=ss,
            modalities=sorted(mods), metadata={"source_row":permitted.get(sub,{})}))
    modalities = sorted({f["modality"] for f in files})
    references=desc.get("ReferencesAndLinks") or []
    citation=references[0] if references else ""
    if not citation or citation.lower().startswith("here will be"):
        citation=desc.get("HowToAcknowledge") or ", ".join(desc.get("Authors",[]))
    dataset = Dataset(dataset_id=dataset_id, dataset_name=desc.get("Name",dataset_id),
        source_repository="Local BIDS", accession_id=dataset_id,
        version=version,
        doi=desc.get("DatasetDOI"), licence=desc.get("License","unspecified"),
        citation=citation,
        modalities=modalities, participant_count=len(participants),
        session_count=sum(len(p.sessions) for p in participants), source_uri=root.as_uri(),
        local_path=str(root), ingestion_status="metadata_imported",
        checksum=checksum(root / "dataset_description.json"),
        metadata={"description":desc,"validation":"Not run through BIDS Validator",
                  "checksum_scope":"dataset_description.json"})
    cohort = Cohort(cohort_id=dataset_id, cohort_name=dataset.dataset_name,
        description="Locally imported BIDS metadata", cohort_type="real", dataset_id=dataset_id,
        participant_ids=[p.participant_id for p in participants],
        provenance={"source":str(root),"description_sha256":dataset.checksum})
    return dataset, cohort, participants, files

