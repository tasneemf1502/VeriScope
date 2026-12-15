"""Noise residual consistency: pasted content often carries a different sensor-noise fingerprint."""
import numpy as np
from ..utils import clamp, finding, clustered, binned_z

ID, NAME, WEIGHT = "noise", "Noise Consistency", 1.0
B = 32


def analyze(ctx):
    global B
    g = np.asarray(ctx["full"].convert("L"), dtype=np.float32)
    B = 16 if g.size < 1_200_000 else 32
    h, w = ((g.shape[0] - 2) // B) * B, ((g.shape[1] - 2) // B) * B
    if h < B * 4 or w < B * 4:
        return {"score": 0, "confidence": 0.1, "findings": [finding("info", "Image too small for noise analysis.")]}
    c = g[1:-1, 1:-1]
    lap = (g[:-2, :-2] - 2 * g[:-2, 1:-1] + g[:-2, 2:] - 2 * g[1:-1, :-2] + 4 * c - 2 * g[1:-1, 2:] + g[2:, :-2] - 2 * g[2:, 1:-1] + g[2:, 2:])
    lap = np.abs(lap[:h, :w]).reshape(h // B, B, w // B, B).transpose(0, 2, 1, 3).reshape(h // B, w // B, -1)
    sigma = 1.4826 * np.median(lap, axis=2) / 6.0          # robust (edges barely move a median)
    cc = c[:h, :w].reshape(h // B, B, w // B, B)
    lum = cc.mean(axis=(1, 3))
    tex = np.percentile(lap, 90, axis=2)                    # how much real detail the block has
    valid = (lum > 12) & (lum < 243)
    # Only compare *flat* areas with each other: there the measured noise is the sensor's, not the scene's. Detail areas would
    # mix scene texture into the number and cause false alarms on perfectly normal photos.
    homo = valid & (tex <= np.percentile(tex[valid], 55)) if valid.sum() >= 60 else valid
    if homo.sum() < 40:
        return {"score": 0, "confidence": 0.2, "findings": [finding("info", "Not enough flat, unclipped area for noise analysis.")]}
    z_v, r_v = binned_z(sigma[homo], [lum[homo]], bins=(3,), floor=0.12, abs_floor=0.15)
    z, ratio = np.zeros(sigma.shape), np.ones(sigma.shape)
    z[homo], ratio[homo] = z_v, r_v
    sig_v = sigma[homo]
    hot = homo & ((ratio < 0.35) | (ratio > 3.0))
    cl = clustered(hot, 3, 0.65)
    frac = float(cl.mean())
    score = clamp(frac / 0.02 * 100)
    med = float(np.median(sig_v))
    f = [finding("info", f"Typical noise level {med:.2f}. {frac*100:.2f}% of the image is made of clustered areas whose noise doesn't match similar-looking areas.")]
    if score > 60:
        f.append(finding("alert", "A connected area has a clearly different noise fingerprint from the rest, suggesting content from another source."))
    elif score > 30:
        f.append(finding("warn", "A small area has slightly different noise. Could be exposure, blur or local retouching."))
    else:
        f.append(finding("good", "Noise fingerprint is consistent across the frame once texture and brightness are accounted for."))
    heat = np.where(cl, np.clip(np.abs(z) / 10, 0.3, 1), np.clip(np.abs(z) / 30, 0, 0.25))
    q = getattr(ctx["pil"], "quantization", None)
    qt = (q or {}).get(0)
    harsh = bool(qt) and (sum(qt) / len(qt)) > 12.0          # roughly JPEG quality <= 85: compression itself rewrites the noise
    conf = 0.3 if harsh else 0.7
    if harsh:
        f.append(finding("info", "This file is compressed fairly hard, which rewrites sensor noise. Confidence of this check is reduced."))
    return {"score": score, "confidence": conf, "findings": f, "heatmap": heat,
            "metrics": {"median_noise": round(med, 3), "clustered_outlier_pct": round(frac * 100, 3)}}
