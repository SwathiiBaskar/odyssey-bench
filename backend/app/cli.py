import argparse
import re
import shutil
import subprocess
from pathlib import Path
from .bids import inspect_bids, checksum
from .storage import Store

def main():
    parser = argparse.ArgumentParser(description="Import BIDS metadata or checksum a local file")
    sub = parser.add_subparsers(dest="command", required=True)
    ingest = sub.add_parser("ingest")
    ingest.add_argument("path", type=Path)
    ingest.add_argument("--dataset-id", required=True)
    ingest.add_argument("--version", default="unspecified")
    digest = sub.add_parser("checksum")
    digest.add_argument("path", type=Path)
    fetch = sub.add_parser("fetch-openneuro", help="Fetch snapshot metadata and optionally selected recordings")
    fetch.add_argument("dataset_id")
    fetch.add_argument("version")
    fetch.add_argument("destination", type=Path)
    fetch.add_argument("--participant", action="append", default=[])
    fetch.add_argument("--modality", action="append", default=[], choices=["BOLD","T1w","DWI","EEG","MEG"])
    args = parser.parse_args()
    if args.command == "checksum":
        print(checksum(args.path))
    elif args.command == "fetch-openneuro":
        if not re.fullmatch(r"ds\d{6}", args.dataset_id) or not re.fullmatch(r"\d+\.\d+\.\d+", args.version):
            parser.error("Use an OpenNeuro accession and semantic snapshot version")
        if any(not re.fullmatch(r"sub-[A-Za-z0-9]+", p) for p in args.participant):
            parser.error("Participant identifiers must have BIDS form sub-01")
        if args.destination.exists():
            parser.error("Destination must not already exist")
        if not shutil.which("openneuro") or not shutil.which("datalad"):
            parser.error("Install the OpenNeuro CLI and DataLad before fetching")
        destination = args.destination.resolve()
        subprocess.run(["openneuro","download","--snapshot",args.version,args.dataset_id,str(destination)],check=True)
        if args.participant or args.modality:
            suffixes = {"BOLD":"bold","T1w":"T1w","DWI":"dwi","EEG":"eeg","MEG":"meg"}
            paths = []
            for path in destination.rglob("*"):
                rel = path.relative_to(destination)
                if any(part.startswith(".") for part in rel.parts):
                    continue
                name = path.name.split(".")[0].split("_")
                if not name or not name[0].startswith("sub-"):
                    continue
                if args.participant and name[0] not in args.participant:
                    continue
                if args.modality and name[-1] not in {suffixes[m] for m in args.modality}:
                    continue
                if path.name.endswith((".nii", ".nii.gz", ".edf", ".fif", ".bdf")):
                    paths.append(str(rel))
            if paths:
                subprocess.run(["datalad","get","--",*paths],cwd=destination,check=True)
            else:
                print("No matching recording paths found; metadata snapshot retained.")
        print(f"Snapshot available at {destination}")
    else:
        dataset, cohort, participants, files = inspect_bids(args.path, args.dataset_id, args.version)
        Store().save_import(dataset, cohort, participants, files)
        print(f"Imported {len(participants)} participants and {len(files)} recording references")

if __name__ == "__main__":
    main()

