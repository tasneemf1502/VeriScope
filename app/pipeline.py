"""Ingest one file (upload or fetched link): detect type, analyse, store results + evidence copy."""
import hashlib
import io
import json
import os
import shutil

from PIL import Image

from . import media
from .engines import analyze_bytes
from .utils import hamming, phash


def file_hashes(path):
    h = {"sha256": hashlib.sha256(), "md5": hashlib.md5(), "sha1": hashlib.sha1()}
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            for x in h.values():
                x.update(chunk)
    return {k: v.hexdigest() for k, v in h.items()}


def ingest(db, data_dir, path, filename, case_id, progress, source=None, platform=None):
    progress("Checking what kind of file this is", 0.02)
    kind = media.kind_of(path, filename)
    h = file_hashes(path)
    size = os.path.getsize(path)
    if kind == "image":
        progress("Running the image checks", 0.2)
        raw = open(path, "rb").read()
        result, visuals = analyze_bytes(raw, filename)
        ph = phash(Image.open(io.BytesIO(raw)).convert("RGB"))
    elif kind == "video":
        result, visuals = media.analyze_video(path, filename, progress, platform)
        ph = result["phash"]
    else:
        result, visuals = media.analyze_audio(path, filename, progress, platform)
        ph = result["phash"]
    progress("Saving the results", 0.98)
    dups = [d for d in db.q("SELECT id,filename,phash,sha256 FROM evidence WHERE kind=?", (kind,)) if hamming(d["phash"], ph) <= 6 or d["sha256"] == h["sha256"]]
    result.update(hashes=h, phash=ph, filename=filename, bytes=size, kind=kind, source=source or {},
                  matches=[{"id": d["id"], "filename": d["filename"], "exact": d["sha256"] == h["sha256"], "distance": hamming(d["phash"], ph)} for d in dups])
    if platform:
        result["notice"] = (f"This file was downloaded from {platform}. {platform} re-encodes everything that is uploaded, which erases many traces in the file itself. "
                            "Checks that depend on the original encoder, metadata and structure were given half weight. Picture and sound checks are less affected.")
    eid = db.add_evidence(case_id, filename, h, ph, size, result, kind, source)
    edir = os.path.join(data_dir, "evidence", str(eid))
    os.makedirs(edir, exist_ok=True)
    for k, v in visuals.items():
        with open(os.path.join(edir, k + ".png"), "wb") as fh:
            fh.write(v)
    if kind != "image":
        ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "bin"
        shutil.copyfile(path, os.path.join(edir, "media." + ext))
    return {"evidence_id": eid, "score": result["score"], "verdict": result["verdict"]}
