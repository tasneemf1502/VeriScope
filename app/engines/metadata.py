"""EXIF / XMP / provenance metadata forensics (reads provenance honestly: Content Credentials are not an AI verdict)."""
import re
from PIL import ExifTags
from ..utils import clamp, finding

ID, NAME, WEIGHT = "metadata", "Metadata Forensics", 1.2
AI_RE = re.compile(r"stable[ _-]?diffusion|midjourney|dall[-·\s]?e\b|adobe firefly|\bfirefly\b|comfyui|automatic1111|novelai|leonardo\.ai|\bsdxl\b|invokeai|\bgemini\b|imagen[ -]?\d|\bopenai\b|ideogram|\bflux\.1\b|\bdreamstudio\b|\bbing image creator\b")
EDITORS = ["photoshop", "gimp", "lightroom", "canva", "snapseed", "pixelmator", "affinity", "paint.net", "facetune", "picsart", "capture one", "illustrator"]


def _xmp(raw):
    i = raw.find(b"<x:xmpmeta")
    if i < 0:
        return ""
    j = raw.find(b"</x:xmpmeta>", i)
    return raw[i:(j + 12 if j > 0 else i + 60000)][:120000].decode("utf-8", "ignore")


def analyze(ctx):
    raw = ctx["bytes"]
    table, f, score, decisive = {}, [], 0, False
    try:
        exif = ctx["pil"].getexif()
    except Exception:
        exif = {}
    for k, v in exif.items():
        name = ExifTags.TAGS.get(k, str(k))
        if isinstance(v, bytes):
            v = v[:40].hex()
        table[name] = str(v)[:120]
    for k, v in ctx["pil"].info.items():
        if isinstance(v, (str, int, float)) and k not in ("exif", "icc_profile"):
            table[f"[{ctx['format']}] {k}"] = str(v)[:160]
    xmp = _xmp(raw)
    text = (" ".join(table.values()) + " " + " ".join(table.keys()) + " " + xmp).lower()
    head = raw[:600000].lower()

    # --- provenance (C2PA / Content Credentials) ---
    has_c2pa = b"c2pa" in head or b"jumbf" in head
    comp = head.count(b"compositewithtrainedalgorithmicmedia")
    pure = head.count(b"trainedalgorithmicmedia") - comp
    ai = sorted(set(AI_RE.findall(text)))
    if pure > 0 or ai:
        score, decisive = 92, True
        why = "Content Credentials declare AI generation" if pure > 0 else f"AI tool named in metadata: {', '.join(ai)}"
        f.append(finding("alert", f"{why}."))
    elif comp > 0:
        score, decisive = 80, True
        f.append(finding("alert", "Content Credentials say part of this image was made or changed by generative AI."))
    elif has_c2pa:
        f.append(finding("good" if b"digitalcapture" in head else "info",
                         "Content Credentials (C2PA) found" + (": signed as a real camera capture." if b"digitalcapture" in head else ". Provenance data on its own does not mean AI or edited.")))

    ed = sorted({t for t in EDITORS if t in text})
    if ed:
        score = max(score, 40)
        f.append(finding("warn", f"Editing software signature: {', '.join(ed)}. The file was processed in an editor. That is common and not proof of deception."))
    if not table and not has_c2pa:
        score = max(score, 10)
        f.append(finding("info", "No metadata. Normal for images shared through WhatsApp, Instagram, screenshots or web downloads; stripped metadata is not a red flag on its own."))
    elif table:
        cam = table.get("Make") or table.get("Model")
        if cam:
            f.append(finding("good", f"Camera info present: {table.get('Make', '')} {table.get('Model', '')}".strip()))
        else:
            f.append(finding("info", "No camera make/model recorded."))
        d1, d2 = table.get("DateTime"), table.get("DateTimeOriginal")
        if d1 and d2 and d1 != d2:
            score = max(score, 18)
            f.append(finding("info", f"Modified time ({d1}) differs from capture time ({d2}): the file was saved again after capture (gallery edit, export or cropping)."))
        if any(k.startswith("GPS") for k in table):
            f.append(finding("info", "GPS data present."))
    if not f:
        f.append(finding("good", "Metadata present and unremarkable."))
    return {"score": clamp(score), "confidence": 0.9 if decisive else 0.5, "findings": f, "table": table, "decisive": decisive,
            "metrics": {"fields": len(table), "ai_markers": len(ai) + (1 if pure else 0), "editor_markers": len(ed), "c2pa": bool(has_c2pa)}}
