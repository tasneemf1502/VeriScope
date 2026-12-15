"""Frequency-domain analysis: periodic peaks are a known fingerprint of GAN / upsampling artifacts."""
import numpy as np
from PIL import Image
from ..utils import clamp, finding, gray, box_blur

ID, NAME, WEIGHT = "spectral", "Frequency Spectrum", 0.8


def analyze(ctx):
    g = gray(ctx["img"])
    n = min(256, (min(g.shape) // 2) * 2)
    if n < 64:
        return {"score": 0, "confidence": 0.1, "findings": [finding("info", "Image too small for FFT analysis.")]}
    y0, x0 = (g.shape[0] - n) // 2, (g.shape[1] - n) // 2
    crop = g[y0:y0 + n, x0:x0 + n]
    res = crop - box_blur(crop, 3)
    win = np.outer(np.hanning(n), np.hanning(n))
    spec = np.log1p(np.abs(np.fft.fftshift(np.fft.fft2(res * win))))
    z = (spec - box_blur(spec, 7)) / (spec.std() + 1e-9)
    yy, xx = np.ogrid[:n, :n]
    r = np.hypot(yy - n / 2, xx - n / 2)
    mask = (r > n * 0.08) & (r < n * 0.48)
    peaks = int((z[mask] > 3.2).sum())
    peak_frac = peaks / mask.sum()
    ring = lambda a, b_: spec[(r >= a * n) & (r < b_ * n)].mean()
    hf = ring(0.30, 0.48) / (ring(0.02, 0.15) + 1e-9)
    score = clamp(peak_frac * 9000 - 12 + (10 if hf < 0.3 else 0))
    f = [finding("info", f"{peaks} isolated spectral peaks; high/low frequency energy ratio {hf:.2f}.")]
    if peak_frac * 9000 > 45:
        f.append(finding("alert", "Periodic spectral peaks found. Common in GAN/diffusion upsampling or resampled content."))
    elif hf < 0.3:
        f.append(finding("warn", "Unusually little high-frequency energy: over-smoothed or heavily processed image."))
    else:
        f.append(finding("good", "Spectrum looks like a natural camera capture (smooth falloff, no grid peaks)."))
    return {"score": score, "confidence": 0.4, "findings": f, "heatmap": spec, "heatmap_kind": "spectrum",
            "metrics": {"peaks": peaks, "hf_ratio": round(float(hf), 3)}}
