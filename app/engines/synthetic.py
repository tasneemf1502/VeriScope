"""Synthetic-image likelihood. Built-in statistical heuristics, plus an optional ONNX deepfake model."""
import os
import numpy as np
from PIL import Image
from ..utils import clamp, finding, gray, box_blur

ID, NAME, WEIGHT = "synthetic", "Synthetic Content Likelihood", 1.2
MODEL = os.path.join(os.path.dirname(__file__), "..", "..", "models", "deepfake.onnx")


def _onnx(img):
    try:
        import onnxruntime as ort
    except ImportError:
        return None
    if not os.path.exists(MODEL):
        return None
    sess = ort.InferenceSession(MODEL)
    x = np.asarray(img.resize((224, 224)), dtype=np.float32) / 255.0
    x = ((x - 0.5) / 0.5).transpose(2, 0, 1)[None]
    out = np.asarray(sess.run(None, {sess.get_inputs()[0].name: x})[0]).ravel()
    return float(1 / (1 + np.exp(-out[-1]))) if out.size < 3 else float(np.exp(out[-1]) / np.exp(out).sum())


def analyze(ctx):
    img = ctx["img"]
    w, h = img.size
    full = ctx.get("full") or img
    fw, fh = full.size
    cx, cy = max(0, (fw - 1024) // 2), max(0, (fh - 1024) // 2)
    g = gray(full.crop((cx, cy, cx + 1024, cy + 1024)))   # judge texture at native resolution, not after downscaling
    try:
        ex = ctx["pil"].getexif()
        has_camera = bool(ex.get(271) or ex.get(272))
    except Exception:
        has_camera = False
    f, pts = [], 0.0
    lap = g[1:-1, 1:-1] * 4 - g[:-2, 1:-1] - g[2:, 1:-1] - g[1:-1, :-2] - g[1:-1, 2:]
    sharp = float(lap.var())
    noise = float((g - box_blur(g, 3)).std())
    hsv = np.asarray(img.convert("HSV"), dtype=np.float64)
    sat_std = float(hsv[..., 1].std())
    uniq = len(np.unique(np.asarray(img.resize((128, 128))).reshape(-1, 3), axis=0)) / (128 * 128)
    if noise < 1.0 and not ctx.get("is_png_screenshot"):
        pts += 22
        f.append(finding("warn", f"Almost no sensor noise ({noise:.2f}). Generators and heavy denoising produce unnaturally clean pixels."))
    if (w % 64 == 0 and h % 64 == 0 and max(w, h) >= 512) and not has_camera:
        pts += 18
        f.append(finding("warn", f"Resolution {w}×{h} matches common generator output sizes (multiples of 64)."))
    if sharp < 25:
        pts += 10
        f.append(finding("info", "Very smooth texture detail (low Laplacian variance)."))
    if uniq > 0.82:
        pts += 10
        f.append(finding("info", "Unusually rich colour variety per pixel."))
    if sat_std > 70:
        pts += 8
        f.append(finding("info", "Highly saturated, stylised colour distribution."))
    if has_camera:
        pts *= 0.3
        f.append(finding("good", "Camera make/model recorded, so statistical 'too clean' hints are discounted."))
    model_p = None
    try:
        model_p = _onnx(img)
    except Exception as e:
        f.append(finding("info", f"ONNX model could not run: {e}"))
    if model_p is not None:
        f.append(finding("alert" if model_p > .6 else "good", f"Deep model probability of synthetic content: {model_p*100:.0f}%."))
        score, conf = 0.65 * model_p * 100 + 0.35 * clamp(pts), 0.9
    else:
        score, conf = min(45.0, clamp(pts * 1.1)), 0.35
        f.append(finding("info", "Heuristic mode (no ONNX model loaded). These are weak statistical hints only, so they are capped and never decide the verdict on their own."))
    if score < 25 and not any(x["level"] == "warn" for x in f):
        f.append(finding("good", "No statistical hallmarks of synthetic generation."))
    return {"score": clamp(score), "confidence": conf, "findings": f,
            "metrics": {"noise_std": round(noise, 2), "laplacian_var": round(sharp, 1), "saturation_std": round(sat_std, 1), "onnx": model_p is not None}}
