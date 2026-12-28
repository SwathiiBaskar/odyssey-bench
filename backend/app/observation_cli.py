import argparse
from pathlib import Path
from .observations import ObservationStore, ProcessingConfig
from .observation_jobs import process

def main():
    parser=argparse.ArgumentParser()
    sub=parser.add_subparsers(dest="command",required=True)
    bids=sub.add_parser("bids")
    bids.add_argument("root",type=Path)
    bids.add_argument("--dataset-id",required=True)
    bids.add_argument("--version",required=True)
    eeg=sub.add_parser("eeg")
    eeg.add_argument("file",type=Path)
    sub.add_parser("demo")
    sub.add_parser("eeg-demo")
    run=sub.add_parser("process")
    run.add_argument("acquisition_id")
    args=parser.parse_args()
    store=ObservationStore()
    if args.command in ("bids","demo"):
        from .bids import inspect_bids
        from .fmri import discover
        root=store.root/"sources"/"ds002422"/"1.1.0" if args.command=="demo" else args.root
        dataset_id="ds002422" if args.command=="demo" else args.dataset_id
        version="1.1.0" if args.command=="demo" else args.version
        store.save_import(*inspect_bids(root,dataset_id,version))
        result=discover(root,dataset_id,version,store)
        for acq in result:
            print(acq["acquisition_id"],acq["participant_id"],acq["task"],acq["run"],flush=True)
    elif args.command in ("eeg","eeg-demo"):
        from .eeg import discover_eeg
        if args.command=="eeg-demo":
            from .fetch_eeg import fetch_eeg
            path=fetch_eeg(store.root)
        else:
            path=args.file
        print(discover_eeg(path,store)["acquisition_id"])
    else:
        acq=store.get("acquisitions",args.acquisition_id)
        if not acq:
            parser.error("Unknown acquisition")
        print(process(store,acq,ProcessingConfig()))

if __name__=="__main__":
    main()
