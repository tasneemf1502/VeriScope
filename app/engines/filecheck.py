"""Container forensics: magic bytes, appended data, JPEG quantisation quality."""
from ..utils import clamp, finding

ID, NAME, WEIGHT = "filecheck", "File Structure Forensics", 0.7
MAGIC = {b"\xff\xd8\xff": "JPEG", b"\x89PNG\r\n\x1a\n": "PNG", b"GIF8": "GIF", b"RIFF": "WEBP", b"BM": "BMP"}
EXT = {"jpg": "JPEG", "jpeg": "JPEG", "png": "PNG", "gif": "GIF", "webp": "WEBP", "bmp": "BMP"}


def _est_quality(pil):
    q = getattr(pil, "quantization", None)
    if not q:
        return None
    t = q.get(0)
    if not t:
        return None
    avg = sum(t) / len(t)
    return int(max(1, min(100, 100 - avg * 0.9))) if avg < 111 else 5


def analyze(ctx):
    raw, ext, f, score = ctx["bytes"], ctx["ext"], [], 0
    real = next((v for k, v in MAGIC.items() if raw.startswith(k)), "UNKNOWN")
    if real == "WEBP" and raw[8:12] != b"WEBP":
        real = "UNKNOWN"
    if EXT.get(ext) and real != EXT[ext]:
        score = 30
        f.append(finding("warn", f"Extension .{ext} does not match the real format ({real}). Often just a download or app that renamed it, but check where it came from."))
    else:
        f.append(finding("good", f"Format signature matches extension ({real})."))
    tail = 0
    benign_tail = False
    if real == "JPEG":
        end = raw.rfind(b"\xff\xd9")
        tail = len(raw) - (end + 2) if end >= 0 else 0
        head = raw[:300000]
        # Motion Photos / gain maps / multi-picture files legitimately carry extra data
        benign_tail = b"ftyp" in raw[-4_000_000:] or b"MotionPhoto" in head or b"MPF\x00" in head or b"GainMap" in head or b"hdrgm" in head
    elif real == "PNG":
        end = raw.rfind(b"IEND")
        tail = len(raw) - (end + 8) if end >= 0 else 0
    if tail > 16 and not benign_tail:
        score = max(score, 55)
        f.append(finding("alert", f"{tail} bytes of unexplained data after the end-of-image marker (possible hidden payload or a spliced file)."))
    elif benign_tail:
        f.append(finding("info", "Extra data after the picture looks like a Motion Photo, gain map or multi-picture block from a phone camera."))
    q = _est_quality(ctx["pil"]) if real == "JPEG" else None
    if q:
        f.append(finding("info", f"Estimated JPEG quality ≈ {q}."))
        if q < 50:
            f.append(finding("info", "Heavy compression reduces the reliability of other forensic signals."))
    px = ctx["img"].size[0] * ctx["img"].size[1]
    bpp = len(raw) * 8 / px
    return {"score": clamp(score), "confidence": 0.7, "findings": f,
            "metrics": {"real_format": real, "bytes": len(raw), "bits_per_pixel": round(bpp, 2), "trailing_bytes": tail, "jpeg_quality": q}}
