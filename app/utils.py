"""Shared helpers: hashing, colour maps, heatmap overlays."""
import hashlib
import io
import numpy as np
from PIL import Image


def hashes(data: bytes) -> dict:
    return {"sha256": hashlib.sha256(data).hexdigest(), "md5": hashlib.md5(data).hexdigest(),
            "sha1": hashlib.sha1(data).hexdigest()}


def phash(img: Image.Image) -> str:
    """64-bit DCT perceptual hash (hex)."""
    g = np.asarray(img.convert("L").resize((32, 32), Image.LANCZOS), dtype=np.float64)
    n = 32
    k = np.arange(n)
    dct = np.cos(np.pi / n * (k[:, None] + 0.5) * k[None, :])  # n x n basis
    low = (dct.T @ g @ dct)[:8, :8]
    bits = (low > np.median(low[1:].ravel() if low.size > 1 else low)).flatten()
    return "%016x" % int("".join("1" if b else "0" for b in bits), 2)


def hamming(a: str, b: str) -> int:
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def gray(img: Image.Image) -> np.ndarray:
    return np.asarray(img.convert("L"), dtype=np.float64)


def box_blur(a: np.ndarray, k: int = 3) -> np.ndarray:
    p = k // 2
    pad = np.pad(a, p, mode="reflect")
    out = np.zeros_like(a)
    for dy in range(k):
        for dx in range(k):
            out += pad[dy:dy + a.shape[0], dx:dx + a.shape[1]]
    return out / (k * k)


def colormap(v: np.ndarray) -> np.ndarray:
    """0..1 array -> RGB uint8 (blue -> cyan -> yellow -> red)."""
    v = np.clip(v, 0, 1)
    stops = np.array([0, .33, .66, 1.0])
    cols = np.array([[20, 40, 140], [30, 190, 220], [250, 220, 60], [220, 30, 40]], dtype=np.float64)
    out = np.stack([np.interp(v, stops, cols[:, c]) for c in range(3)], axis=-1)
    return out.astype(np.uint8)


def to_png(arr_or_img) -> bytes:
    img = arr_or_img if isinstance(arr_or_img, Image.Image) else Image.fromarray(arr_or_img)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def heat_image(m: np.ndarray, size) -> Image.Image:
    """Normalised 2-D map -> coloured PNG-ready image at `size` (w, h)."""
    m = np.asarray(m, dtype=np.float64)
    lo, hi = np.percentile(m, 1), np.percentile(m, 99.5)
    n = (m - lo) / (hi - lo + 1e-9)
    return Image.fromarray(colormap(n)).resize(size, Image.BILINEAR)


def clamp(x, lo=0.0, hi=100.0):
    return float(max(lo, min(hi, x)))


def finding(level, text):
    return {"level": level, "text": text}  # level: info | warn | alert | good


def clustered(mask: np.ndarray, k: int = 3, need: float = 0.6) -> np.ndarray:
    """Keep only flagged cells that have enough flagged neighbours (isolated blips are normal in real photos)."""
    m = mask.astype(np.float64)
    if min(m.shape) < k:
        return np.zeros_like(mask, dtype=bool)
    p = k // 2
    pad = np.pad(m, p)
    s = np.zeros_like(m)
    for dy in range(k):
        for dx in range(k):
            s += pad[dy:dy + m.shape[0], dx:dx + m.shape[1]]
    return mask & (s / (k * k) >= need)


def binned_z(values: np.ndarray, keys, bins=(5, 3), floor=0.08, abs_floor=0.0):
    """Robust z-score of `values` against blocks that look alike (same texture / brightness bin).

    Real photos vary a lot between flat sky and detailed foliage. Comparing like with like removes that natural variation,
    so what remains is genuinely unusual. Returns (z, ratio_to_bin_median)."""
    v = np.asarray(values, dtype=np.float64).ravel()
    total = max(1, v.size // 40)                      # keep >= ~40 blocks per bin, otherwise the "like with like" stats get noisy
    room, fitted = total, []
    for nb in bins:                                      # shrink the later keys first when there are few blocks
        nb = max(1, min(nb, room))
        fitted.append(nb)
        room = max(1, room // nb)
    bins = tuple(fitted)
    ids = np.zeros(v.size, dtype=np.int64)
    for key, nb in zip(keys, bins):
        k = np.asarray(key, dtype=np.float64).ravel()
        edges = np.quantile(k, np.linspace(0, 1, nb + 1)[1:-1])
        ids = ids * nb + np.digitize(k, edges)
    z = np.zeros(v.size)
    ratio = np.ones(v.size)
    glob_med = np.median(v)
    glob_mad = np.median(np.abs(v - glob_med))
    for i in np.unique(ids):
        sel = ids == i
        if sel.sum() < 25:
            med, mad = glob_med, glob_mad
        else:
            med = np.median(v[sel])
            mad = np.median(np.abs(v[sel] - med))
        scale = 1.4826 * mad + max(floor * abs(med), abs_floor) + 1e-9
        z[sel] = (v[sel] - med) / scale
        ratio[sel] = v[sel] / (med + 1e-9)
    return z, ratio


def largest_blob(mask: np.ndarray) -> int:
    """Size (cells) of the biggest 8-connected group of True cells."""
    m = np.asarray(mask, dtype=bool)
    seen = np.zeros_like(m)
    H, W = m.shape
    best = 0
    for y0, x0 in zip(*np.nonzero(m)):
        if seen[y0, x0]:
            continue
        stack, n = [(y0, x0)], 0
        seen[y0, x0] = True
        while stack:
            y, x = stack.pop()
            n += 1
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    yy, xx = y + dy, x + dx
                    if 0 <= yy < H and 0 <= xx < W and m[yy, xx] and not seen[yy, xx]:
                        seen[yy, xx] = True
                        stack.append((yy, xx))
        best = max(best, n)
    return best
