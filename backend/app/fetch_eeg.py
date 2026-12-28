"""Fetch one independent PhysioNet EDF and verify its published SHA-256."""
import hashlib
import time
import urllib.request
from pathlib import Path

BASE="https://physionet.org/files/eegmmidb/1.0.0/"
RECORDING="S001/S001R01.edf"

def read_url(url):
    for attempt in range(8):
        try:
            request=urllib.request.Request(url,headers={"User-Agent":"NeuralWorldLab/1.0"})
            with urllib.request.urlopen(request,timeout=60) as response:
                return response.read()
        except OSError:
            if attempt==7:
                raise
            time.sleep(min(8,2**attempt))

def fetch_eeg(root: Path):
    manifest=read_url(BASE+"SHA256SUMS.txt").decode("utf-8")
    expected=next(line.split()[0] for line in manifest.splitlines()
                  if line.split() and line.split()[-1]==RECORDING)
    path=root/"sources"/"eegmmidb"/"1.0.0"/RECORDING
    data=path.read_bytes() if path.exists() else read_url(BASE+RECORDING)
    if hashlib.sha256(data).hexdigest()!=expected:
        raise ValueError("PhysioNet recording checksum mismatch")
    path.parent.mkdir(parents=True,exist_ok=True)
    if not path.exists():
        path.write_bytes(data)
    path.with_suffix(".sha256").write_text(expected+"  "+RECORDING+"\n",encoding="utf-8")
    return path
