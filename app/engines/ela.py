"""Error Level Analysis: re-compress and look for regions that react differently to the *same* kind of texture."""
import io
import numpy as np
from PIL import Image
from ..utils import clamp, finding, clustered, binned_z, largest_blob

ID, NAME, WEIGHT = "ela", "Error Level Analysis", 1.1
B = 16


def analyze(ctx):
    full = ctx["full"]
    is_jpeg = ctx["format"] == "JPEG"
    buf = io.BytesIO()
    full.save(buf, "JPEG", quality=90)
    buf.seek(0)
    a = np.asarray(full, dtype=np.float32)
    b = np.asarray(Image.open(buf).convert("RGB"), dtype=np.float32)
    diff = np.abs(a - b).mean(axis=2)
    ycc = np.asarray(full.convert("YCbCr"), dtype=np.float32)
    lum = ycc[..., 0]
    h, w = (diff.shape[0] // B) * B, (diff.shape[1] // B) * B
    if h < B * 6 or w < B * 6:
        return {"score": 0, "confidence": 0.1, "findings": [finding("info", "Image too small for ELA.")]}
    blk = lambda m: m[:h, :w].reshape(h // B, B, w // B, B)
    d = blk(diff).mean(axis=(1, 3))
    # Detail = luminance edges + colour edges. Colour edges (red on dark, text, neon) recompress badly in perfectly genuine photos.
    tex = np.zeros((h, w), dtype=np.float32)
    for ch, wt in ((0, 1.0), (1, 2.0), (2, 2.0)):
        c = ycc[..., ch]
        tex += wt * (np.pad(np.abs(np.diff(c, axis=1)), ((0, 0), (0, 1)))[:h, :w] + np.pad(np.abs(np.diff(c, axis=0)), ((0, 1), (0, 0)))[:h, :w])
    t = blk(tex).mean(axis=(1, 3))
    l = blk(lum).mean(axis=(1, 3))
    z, ratio = binned_z(d, [t, l], bins=(8, 3), abs_floor=0.12)
    z, ratio = z.reshape(d.shape), ratio.reshape(d.shape)
    valid = (l > 8) & (l < 247)
    hot = valid & (z > 3.0) & (ratio > 2.0) & (d > 0.3)
    cold = valid & (z < -3.5) & (ratio < 0.4) & (d > 0.15)
    cl = clustered(hot | cold, 3, 0.55)
    frac = float(cl.mean())
    blob = largest_blob(cl) / cl.size
    score = clamp(frac / 0.007 * 100)
    if not is_jpeg:
        score = min(score, 55)
    conf = 0.8 if is_jpeg else 0.4
    mean = float(d.mean())
    f = [finding("info", f"Mean error level {mean:.2f}. {frac*100:.2f}% of the image is made of clustered blocks that recompress unlike similar-looking areas.")]
    if score > 60:
        f.append(finding("alert", "A connected area recompresses very differently from other areas with the same texture. This is typical of pasted or retouched regions."))
    elif score > 30:
        f.append(finding("warn", "A small area reacts a little differently. Could be a local edit, or just an odd patch of texture."))
    else:
        f.append(finding("good", "Error levels are consistent with the texture everywhere. No odd patches found."))
    if not is_jpeg:
        f.append(finding("info", "Source is not JPEG, so ELA is less reliable (confidence reduced)."))
    heat = np.where(cl, np.clip(np.abs(z) / 8, 0.3, 1), np.clip(np.abs(z) / 24, 0, 0.25))
    return {"score": score, "confidence": conf, "findings": f, "heatmap": heat,
            "metrics": {"mean_error": round(mean, 3), "clustered_outlier_pct": round(frac * 100, 3), "largest_area_pct": round(blob * 100, 3)}}
