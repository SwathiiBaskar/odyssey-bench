"""Read only observation artifacts. Simulator archives are never opened here."""
import json
import sqlite3
from pathlib import Path
import numpy as np
from .models import resolved_data_dir
from .fetch_demo import digest


class InputUnavailable(ValueError):
    pass


def load_input(oid, root=None):
    if not oid or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for c in oid):
        raise InputUnavailable("Invalid observation identifier")
    root = Path(root) if root else resolved_data_dir()
    db = root/"metadata.sqlite3"
    if not db.exists():
        raise InputUnavailable("Observation database unavailable")
    uri=db.resolve().as_uri()+"?mode=ro"
    with sqlite3.connect(uri, uri=True) as conn:
        table = "sim_observations" if oid.startswith("sim-") else "observations"
        try:
            row = conn.execute(f"SELECT document FROM {table} WHERE id=?", (oid,)).fetchone()
        except sqlite3.OperationalError as exc:
            raise InputUnavailable("Observation table unavailable") from exc
    if not row:
        raise InputUnavailable("Observation not found")
    meta = json.loads(row[0])
    simulated = table == "sim_observations"
    if simulated and meta.get("status") in ("failed_qc","corrupted_metadata","channel_order_mismatch"):
        raise InputUnavailable("Observation failed integrity assessment; inspect its lineage first")
    if simulated:
        with sqlite3.connect(uri,uri=True) as conn:
            lineage=conn.execute("SELECT document FROM observation_lineage WHERE id=?",(oid,)).fetchone()
        if lineage:
            for key in ("atlas_id","atlas_version"):
                meta.setdefault(key,json.loads(lineage[0]).get(key))
    folder = root/("simulated_observations" if simulated else "observations")/oid
    names = ["signal.npy"] if simulated else ["signal.npy", "time.npy", "valid.npy", "frame_status.npy"]
    hashes = {}
    expected = meta.get("provenance", {}).get("file_checksums", {})
    for name in names:
        path = folder/name
        if not path.is_file():
            raise InputUnavailable("Missing artifact: "+name)
        hashes[name] = digest(path)
        if name in expected and hashes[name] != expected[name]:
            raise InputUnavailable("Artifact checksum mismatch: "+name)
    values = np.asarray(np.load(folder/"signal.npy", allow_pickle=False), dtype=float)
    if values.ndim != 2:
        raise InputUnavailable("Expected time by node signal")
    if simulated:
        time = np.arange(len(values), dtype=float)
        valid = np.isfinite(values)
        labels = meta.get("region_ids") if meta["modality"]=="fMRI" else meta.get("channel_ids")
        step, unit = 1., "tick"
    else:
        time = np.load(folder/"time.npy", allow_pickle=False)
        valid = np.load(folder/"valid.npy", allow_pickle=False) & np.isfinite(values)
        labels = meta["region_ids"] if meta["modality"]=="fMRI" else meta["channel_ids"]
        step = meta["repetition_time"] if meta["modality"]=="fMRI" else 1/meta["sampling_frequency"]
        unit = "s"
    if not labels or len(labels)!=values.shape[1] or len(time)!=len(values) or valid.shape!=values.shape:
        raise InputUnavailable("Observation axes do not match")
    if not np.isfinite(step) or step<=0:
        raise InputUnavailable("Invalid sampling interval")
    values[~valid] = np.nan
    events = []
    event_hash = None
    motion = None
    frame_status = None
    dvars = None
    extended_qc = {}
    if not simulated and meta["modality"]=="EEG":
        with sqlite3.connect(uri,uri=True) as conn:
            try:
                records=conn.execute("SELECT document FROM observation_lineage").fetchall()
            except sqlite3.OperationalError:
                records=[]
            for (document,) in records:
                record=json.loads(document)
                report=record.get("report",{})
                if record.get("parent_observation_id")!=oid or "eeg" not in report:
                    continue
                if report.get("source_checksum")!=meta["checksum"]:
                    continue
                path=root/"quality_reports"/record["observation_id"]/"report.json"
                if path.is_file() and digest(path)==record.get("checksum"):
                    extended_qc=json.loads(path.read_text(encoding="utf-8")).get("eeg",{})
                    hashes["eeg_qc_report.json"]=digest(path)
                    break
    for source in meta.get("source_files", []):
        path = Path(source["path"])
        if path.name.endswith("_events.tsv") and path.is_file():
            import csv
            if source.get("sha256") and digest(path)!=source["sha256"]:
                raise InputUnavailable("Task events checksum changed")
            event_hash = digest(path)
            with path.open(encoding="utf-8-sig", newline="") as f:
                for event in csv.DictReader(f, delimiter="\t"):
                    try:
                        onset, duration = float(event["onset"]), float(event["duration"])
                        if np.isfinite([onset,duration]).all() and duration>=0:
                            events.append({"onset":onset,"duration":duration,"trial_type":event.get("trial_type","task")})
                    except (KeyError, ValueError):
                        continue
    if not simulated and (folder/"motion.npy").is_file():
        motion = np.load(folder/"motion.npy", allow_pickle=False)
        hashes["motion.npy"] = digest(folder/"motion.npy")
    if not simulated:
        frame_status=np.load(folder/"frame_status.npy",allow_pickle=False)
        if (folder/"dvars.npy").is_file():
            dvars=np.load(folder/"dvars.npy",allow_pickle=False)
            hashes["dvars.npy"]=digest(folder/"dvars.npy")
    if event_hash:
        hashes["events.tsv"] = event_hash
    info = {k:meta.get(k) for k in ("observation_id","participant_id","session_id","session_index","dataset_id",
            "world_id","modality","origin","atlas_id","atlas_version","task","run","checksum",
            "processing_configuration","acquisition_configuration","configuration_changes","quality_metrics",
            "missingness_summary","preprocessing_status","data_units","acquisition_metadata","source_origin")}
    info.update(node_ids=labels, time_unit=unit, step=float(step), input_files=hashes, events=events,
                simulated=simulated, source_quality=meta.get("quality",{}),extended_qc=extended_qc)
    return {"info":info,"values":values,"valid":valid,"time":time,"motion":motion,
            "frame_status":frame_status,"dvars":dvars}
