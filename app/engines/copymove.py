"""Copy-move (clone) detection by block matching with shift-vector voting."""
from collections import Counter, defaultdict
import numpy as np
from PIL import Image
from numpy.lib.stride_tricks import sliding_window_view
from ..utils import clamp, finding, gray, box_blur

ID, NAME, WEIGHT = "copymove", "Copy-Move Detection", 1.1
B, S = 16, 3


def analyze(ctx):
    g0 = gray(ctx["img"])
    scale = 720 / max(g0.shape)
    if scale < 1:
        g = np.asarray(ctx["img"].convert("L").resize((int(g0.shape[1] * scale), int(g0.shape[0] * scale)), Image.LANCZOS), dtype=np.float64)
    else:
        g, scale = g0, 1.0
    if min(g.shape) < B * 3:
        return {"score": 0, "confidence": 0.1, "findings": [finding("info", "Image too small for clone detection.")]}
    g = box_blur(box_blur(g, 3), 3)   # soften sensor noise and sub-pixel misalignment between source and pasted copy
    win = sliding_window_view(g, (B, B))[::S, ::S]
    ny, nx = win.shape[:2]
    feat = win.reshape(ny, nx, 4, 4, 4, 4).mean(axis=(3, 5)).reshape(ny, nx, 16)
    var = win.reshape(ny, nx, -1).std(axis=2)
    feat = feat - feat.mean(axis=2, keepdims=True)
    KEYS = ([0, 3, 5, 6, 9, 10, 12, 15], [1, 2, 4, 7, 8, 11, 13, 14])   # two independent bit-sets: a noisy sign flip can't hide a match from both
    norm = np.linalg.norm(feat, axis=2) + 1e-9
    votes, pairs, seen = Counter(), defaultdict(list), set()
    Q = 2 * S                                                           # vote cell: copies are rarely aligned to our window grid
    for ks in KEYS:
        buckets = defaultdict(list)
        for iy in range(ny):
            for ix in range(nx):
                if var[iy, ix] < 7:
                    continue
                buckets[tuple((feat[iy, ix, ks] > 0).astype(int))].append((iy, ix))
        for members in buckets.values():
            members = members[:40]
            for i in range(len(members)):
                for j in range(i + 1, len(members)):
                    (ay, ax), (by, bx) = members[i], members[j]
                    if ((ay, ax), (by, bx)) in seen:
                        continue
                    dy, dx = (by - ay) * S, (bx - ax) * S
                    if np.hypot(dy, dx) < B * 4:
                        continue
                    cos = float(feat[ay, ax] @ feat[by, bx]) / (norm[ay, ax] * norm[by, bx])
                    if cos < 0.97 or abs(norm[ay, ax] / norm[by, bx] - 1) > 0.25:
                        continue
                    seen.add(((ay, ax), (by, bx)))
                    if dx < 0 or (dx == 0 and dy < 0):
                        dy, dx = -dy, -dx
                    k = (round(dy / Q), round(dx / Q))
                    votes[k] += 1
                    pairs[k].append(((ay, ax), (by, bx)))
    # merge neighbouring vote cells (a true shift of 170px lands in two adjacent cells depending on window phase)
    merged = Counter()
    for (ky, kx), n in votes.items():
        merged[(ky, kx)] = sum(votes.get((ky + a_, kx + b_), 0) for a_ in (-1, 0, 1) for b_ in (-1, 0, 1))
    if merged:
        top = merged.most_common(1)[0][0]
        pairs[top] = [pr for a_ in (-1, 0, 1) for b_ in (-1, 0, 1) for pr in pairs.get((top[0] + a_, top[1] + b_), [])]
        votes = Counter({k: v for k, v in votes.items()})
        votes[top] = merged[top]
    heat = np.zeros((ny, nx))
    best, n_best = (0, 0), 0
    if votes:
        best, n_best = votes.most_common(1)[0]
        for (a, b_) in pairs[best]:
            heat[a] = heat[b_] = 1
    score = min(75.0, clamp((n_best - 25) * 1.1))
    f = []
    repetitive = False
    if n_best:
        near = lambda k: abs(k[0] - best[0]) <= 2 and abs(k[1] - best[1]) <= 2
        second = max([n for k, n in votes.items() if not near(k)] or [0])
        pts = np.array([a for a, _ in pairs[best]])
        span = (np.ptp(pts[:, 0]) / ny, np.ptp(pts[:, 1]) / nx)
        # Bricks, fabric, grass and windows repeat naturally: many shifts match equally well, or the matches spread over the whole frame.
        src = {a for a, _ in pairs[best]}
        dst = {b_ for _, b_ in pairs[best]}
        chain = len(src & dst) / max(1, len(dst))                      # A->B->C chains = a repeating pattern, not a paste
        harmonic = sum(n for k, n in votes.items() if (abs(k[0] - 2 * best[0]) <= 2 and abs(k[1] - 2 * best[1]) <= 2))
        if second >= 0.5 * n_best or chain > 0.2 or harmonic >= 0.25 * n_best or (span[0] > 0.55 and span[1] > 0.55) or (max(span) > 0.5 and min(span) < 0.2):
            repetitive = True
            score = min(score, 25)
    if score > 55:
        f.append(finding("alert", f"{n_best} matching block pairs share one displacement vector (about {abs(best[1])*Q/scale:.0f}px across, {abs(best[0])*Q/scale:.0f}px down). Strong sign of cloned regions."))
    elif score > 20:
        f.append(finding("warn", f"{n_best} similar block pairs found. Could be repeating texture or a small clone."))
    elif repetitive:
        f.append(finding("info", "Repeating pattern found (bricks, fabric, leaves, windows...). Natural repetition is not treated as cloning."))
    else:
        f.append(finding("good", "No consistent cloned regions found."))
    import os
    if os.environ.get("CMDBG"): print("best",best,n_best,"second",second if n_best else 0,"chain",chain if n_best else 0,"harm",harmonic if n_best else 0,"span",span if n_best else 0, sorted(votes.items(),key=lambda x:-x[1])[:6])
    return {"score": score, "confidence": 0.65, "findings": f, "heatmap": heat, "decisive": bool(score >= 60 and not repetitive),
            "metrics": {"best_shift_votes": int(n_best)}}
