"""Fetch a small version-pinned OpenNeuro subset and the CBIG atlas."""
import argparse
import base64
import hashlib
import json
import re
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = "https://api.github.com/repos/OpenNeuroDatasets/ds002422"
ATLAS_REPO = "https://api.github.com/repos/ThomasYeoLab/CBIG"
ATLAS_DIR = "stable_projects/brain_parcellation/Schaefer2018_LocalGlobal/Parcellations/MNI"
ATLAS_NAME = "Schaefer2018_100Parcels_7Networks_order_FSLMNI152_1mm.nii.gz"
ATLAS_BLOB = "a4c6a9262708f0f3cb2249caa4aa834943103d65"
LUT_NAME = "Schaefer2018_100Parcels_7Networks_order_FSLMNI152_1mm.Centroid_RAS.csv"
LUT_BLOB = "acc2cf3c98d17467ef9796a11bc8115ebcf2a18d"
TEMPLATE_BLOB = "3bd6af20dfdb896c197441bb91fb5fb6f560b652"
TEMPLATE_NAME = "MNI152_T1_1mm_brain.nii.gz"

def verify_atlas(directory):
    expected = {ATLAS_NAME:ATLAS_BLOB,LUT_NAME:LUT_BLOB,TEMPLATE_NAME:TEMPLATE_BLOB}
    for name, sha in expected.items():
        data=(directory/name).read_bytes()
        actual=hashlib.sha1(f"blob {len(data)}\0".encode()+data).hexdigest()
        if actual != sha:
            raise ValueError("Pinned atlas resource checksum mismatch: "+name)

def request(url):
    for attempt in range(3):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers={
                "User-Agent":"NeuralWorldLab/1.0"}), timeout=60)
        except OSError:
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)

def api(url):
    with request(url) as response:
        return json.load(response)

def blob(repo, sha):
    data = base64.b64decode(api(repo+"/git/blobs/"+sha)["content"])
    git_hash = hashlib.sha1(f"blob {len(data)}\0".encode()+data).hexdigest()
    if git_hash != sha:
        raise ValueError("Git blob checksum mismatch")
    return data

def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024), b""):
            h.update(chunk)
    return h.hexdigest()

def download_annex(url, partial, size):
    # Resume in bounded ranges so a stalled connection cannot lose the whole file.
    offset = partial.stat().st_size if partial.exists() else 0
    if offset > size:
        raise ValueError("Partial file exceeds expected size")
    def read_range(bounds):
        start,end=bounds
        for attempt in range(12):
            try:
                req = urllib.request.Request(url, headers={"Range":f"bytes={start}-{end}",
                    "User-Agent":"NeuralWorldLab/1.0"})
                with urllib.request.urlopen(req, timeout=40) as response:
                    if response.status != 206:
                        raise ValueError("Server did not honor the requested byte range")
                    chunk = response.read()
                if len(chunk) != end-start+1:
                    raise OSError("Incomplete range response")
                return chunk
            except OSError:
                if attempt == 11:
                    raise
                time.sleep(min(8,2 ** attempt))
    bounds=[(i,min(size-1,i+1024*1024-1)) for i in range(offset,size,1024*1024)]
    with partial.open("ab") as out, ThreadPoolExecutor(max_workers=4) as pool:
        for chunk in pool.map(read_range,bounds):
            out.write(chunk)
            out.flush()
            offset += len(chunk)
            print(f"{partial.name}: {offset}/{size}", flush=True)

def fetch(root: Path, participant="sub-01", task="arithm", run="01", session=None, modality="BOLD"):
    if modality not in ("BOLD","T1w"):
        raise ValueError("Unsupported modality")
    root = root.resolve()
    source = root/"sources"/"ds002422"/"1.1.0"
    atlas = root/"atlases"/"schaefer2018"
    source.mkdir(parents=True, exist_ok=True)
    atlas.mkdir(parents=True, exist_ok=True)
    tree = api(REPO+"/git/trees/1.1.0?recursive=1")
    if tree.get("truncated"):
        raise ValueError("Source manifest is incomplete")
    wanted = []
    for entry in tree["tree"]:
        p = entry["path"]
        if entry["type"] != "blob":
            continue
        root_metadata = "/" not in p and (p in ("dataset_description.json","participants.tsv",
            "participants.json","README","README.txt") or p.endswith(("_bold.json","_T1w.json")))
        name=Path(p).name
        ent=dict(x.split("-",1) for x in name.split(".")[0].split("_") if "-" in x)
        same_person=p.startswith(participant+"/") and ent.get("sub")==participant[4:]
        same_session=(ent.get("ses")==session) if session else ("ses" not in ent)
        functional=(modality=="BOLD" and same_person and same_session and ent.get("task")==task and
                    ent.get("run")==run and ("_bold." in name or "_events." in name))
        anatomical=(same_person and same_session and name.endswith(("_T1w.nii","_T1w.nii.gz","_T1w.json")))
        selected = functional or anatomical
        if root_metadata or selected:
            wanted.append(entry)
    suffixes=("_bold.nii","_bold.nii.gz") if modality=="BOLD" else ("_T1w.nii","_T1w.nii.gz")
    if not any(e["path"].endswith(suffixes) for e in wanted):
        raise ValueError("No "+modality+" image matches the selected BIDS entities")
    manifest = []
    for entry in wanted:
        rel, sha = entry["path"], entry["sha"]
        path = source/rel
        path.parent.mkdir(parents=True, exist_ok=True)
        content = blob(REPO, sha)
        pointer = re.search(rb"(MD5|SHA256)E?-s(\d+)--([a-f0-9]+)", content) if entry["mode"] == "120000" else None
        if entry["mode"] == "120000":
            if not pointer:
                raise ValueError("Unsupported annex key: "+rel)
            algorithm, size, expected = pointer.groups()
            algorithm = algorithm.decode().lower()
            if not path.exists():
                partial = path.with_name(path.name+".partial")
                download_annex("https://s3.us-east-1.amazonaws.com/openneuro.org/ds002422/"+rel, partial, int(size))
                h = hashlib.new(algorithm)
                with partial.open("rb") as f:
                    for chunk in iter(lambda:f.read(1024*1024), b""):
                        h.update(chunk)
                if h.hexdigest() != expected.decode() or partial.stat().st_size != int(size):
                    raise ValueError("Versioned annex checksum mismatch: "+rel)
                partial.replace(path)
            h = hashlib.new(algorithm)
            with path.open("rb") as f:
                for chunk in iter(lambda:f.read(1024*1024), b""):
                    h.update(chunk)
            if h.hexdigest() != expected.decode() or path.stat().st_size != int(size):
                raise ValueError("Local annex checksum mismatch: "+rel)
        else:
            if path.exists() and path.read_bytes() != content:
                raise ValueError("Refusing to overwrite changed source: "+rel)
            path.write_bytes(content)
        manifest.append({"path":rel,"git_blob":sha,"sha256":digest(path),"size":path.stat().st_size})
    image = atlas/ATLAS_NAME
    atlas_data = blob(ATLAS_REPO, ATLAS_BLOB)
    if image.exists() and image.read_bytes() != atlas_data:
        raise ValueError("Local atlas differs from pinned atlas")
    image.write_bytes(atlas_data)
    lut = blob(ATLAS_REPO, LUT_BLOB)
    (atlas/LUT_NAME).write_bytes(lut)
    template = atlas/TEMPLATE_NAME
    template.write_bytes(blob(ATLAS_REPO, TEMPLATE_BLOB))
    manifest_path=root/"demo-source-manifest.json"
    previous=json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    merged={r["path"]:r for r in previous.get("source_files",[])}
    merged.update({r["path"]:r for r in manifest})
    manifest_path.write_text(json.dumps({
        "dataset_id":"ds002422","version":"1.1.0","source_files":list(merged.values()),
        "atlas":{"name":ATLAS_NAME,"git_blob":ATLAS_BLOB,"sha256":digest(image),
                 "lut":LUT_NAME,"lut_git_blob":LUT_BLOB,"lut_sha256":digest(atlas/LUT_NAME),
                 "template":template.name,"template_git_blob":TEMPLATE_BLOB,"template_sha256":digest(template)}
    },indent=2),encoding="utf-8")
    return source, atlas

if __name__ == "__main__":
    from .models import resolved_data_dir
    parser = argparse.ArgumentParser()
    parser.add_argument("--root",type=Path,default=resolved_data_dir())
    parser.add_argument("--version",choices=["1.1.0"],default="1.1.0")
    parser.add_argument("--participant",default="sub-01")
    parser.add_argument("--task",default="arithm")
    parser.add_argument("--run",default="01")
    parser.add_argument("--session")
    parser.add_argument("--modality",choices=["BOLD","T1w"],default="BOLD")
    args = parser.parse_args()
    print(fetch(args.root,args.participant,args.task,args.run,args.session,args.modality))
