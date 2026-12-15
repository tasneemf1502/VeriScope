"""Engine registry, orchestration and score fusion with explainability."""
import io
import numpy as np
from PIL import Image
from . import ela, noise, spectral, copymove, metadata, filecheck, synthetic
from ..utils import heat_image, to_png, clamp

ENGINES = [metadata, filecheck, ela, noise, spectral, copymove, synthetic]
VERDICTS = [(30, "Likely Authentic", "good"), (50, "Inconclusive", "info"), (70, "Likely Manipulated", "warn"), (101, "Highly Suspicious", "alert")]


def verdict_for(score):
    return next((v, c) for lim, v, c in VERDICTS if score < lim)


def engine_info():
    return [{"id": e.ID, "name": e.NAME, "weight": e.WEIGHT, "doc": (e.__doc__ or "").strip()} for e in ENGINES]


def analyze_bytes(raw: bytes, filename: str):
    pil = Image.open(io.BytesIO(raw))
    pil.load()
    img = pil.convert("RGB")
    if max(img.size) > 2400:
        img.thumbnail((2400, 2400))
    full = pil.convert("RGB")  # native resolution: JPEG grid and sensor noise are only meaningful before any resizing
    if full.size[0] * full.size[1] > 24_000_000:
        w, h = full.size
        cw, ch = min(w, 5000), min(h, 4800)
        full = full.crop(((w - cw) // 2, (h - ch) // 2, (w - cw) // 2 + cw, (h - ch) // 2 + ch))
    ctx = {"img": img, "full": full, "pil": pil, "bytes": raw, "format": pil.format, "ext": filename.rsplit(".", 1)[-1].lower() if "." in filename else ""}
    results, visuals = [], {}
    for e in ENGINES:
        try:
            r = e.analyze(ctx)
        except Exception as ex:  # one failing engine must not sink the case
            r = {"score": 0, "confidence": 0, "findings": [{"level": "info", "text": f"Engine error: {ex}"}]}
        r.update(id=e.ID, name=e.NAME, weight=e.WEIGHT)
        hm = r.pop("heatmap", None)
        if hm is not None:
            kind = r.pop("heatmap_kind", "overlay")
            if kind == "spectrum":
                visuals[e.ID] = to_png(heat_image(hm, (512, 512)))
            else:
                over = Image.blend(img, heat_image(hm, img.size).convert("RGB"), 0.55)
                visuals[e.ID] = to_png(over)
            r["has_visual"] = True
        r["score"] = round(r["score"], 1)
        results.append(r)
    fused = fuse(results)
    visuals["original"] = to_png(img)
    return {**fused, "engines": results, "size": list(img.size), "format": pil.format, "media_type": "image",
            "visual_list": [{"id": k, "label": n, "overlay": o} for k, n, o in
                            (("ela", "ELA map", True), ("noise", "Noise map", True), ("spectral", "Spectrum", False), ("copymove", "Clone matches", True)) if k in visuals]}, visuals


def fuse(results):
    """Combine engine results (each with score, confidence, weight) into one verdict. Adds `contribution` to every result.

    One noisy check must never condemn a file on its own. The score is a weight x confidence average, and it is only
    lifted above that average when
      * a *decisive* check fires (e.g. an AI provenance marker or an unmistakable clone), or
      * two or more independent checks agree that something is off."""
    wsum = sum(r["weight"] * r["confidence"] for r in results) or 1
    base = sum(r["weight"] * r["confidence"] * r["score"] for r in results) / wsum
    floor = 0.0
    for r in results:
        if r.get("decisive") and r["confidence"] >= 0.5:
            floor = max(floor, 0.85 * r["score"])
    firing = sorted((r["score"] for r in results if r["confidence"] >= 0.5 and not r.get("decisive") and r["score"] >= 45), reverse=True)
    if len(firing) >= 2:
        floor = max(floor, 0.85 * firing[1] + 5)
    elif firing and firing[0] >= 60:
        floor = max(floor, 0.45 * firing[0])  # one strong finding alone: "Inconclusive, take a closer look", never "manipulated"
    final = clamp(max(base, floor))
    for r in results:
        r["contribution"] = round(100 * r["weight"] * r["confidence"] * r["score"] / (wsum * max(final, 1)), 1) if final else 0
    v, level = verdict_for(final)
    top = sorted(results, key=lambda r: -r["score"] * r["confidence"])[:3]
    reasons = [f"{r['name']} ({r['score']:.0f}/100)" for r in top if r["score"] >= 30]
    summary = (f"Overall suspicion score {final:.0f}/100: {v}. " +
               (f"Main drivers: {', '.join(reasons)}." if reasons else "No check raised a notable concern."))
    conf = clamp(100 * wsum / sum(r["weight"] for r in results))
    return {"score": round(final, 1), "confidence": round(conf), "verdict": v, "level": level, "summary": summary}
