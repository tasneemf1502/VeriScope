"""Shared plumbing for the video and audio engines: registry decorator, robust statistics, event helpers."""
import numpy as np

from ..utils import clamp, finding  # noqa: F401  (re-exported for the engine modules)


def engine(registry, id, name, weight, does, good, info, bad, limit, recode=False):
    """Register an analysis function as an engine.

    recode=True marks checks that depend on the original container/encoder, which social platforms rewrite;
    their confidence is halved for files that came from a platform link."""
    def deco(fn):
        fn.ID, fn.NAME, fn.WEIGHT, fn.RECODE = id, name, weight, recode
        fn.EXPLAIN = dict(does=does, good=good, info=info, bad=bad, limit=limit)
        fn.analyze = fn
        registry.append(fn)
        return fn
    return deco


def ev(t, label, level="warn", end=None, kind="edit"):
    """One moment on the timeline. level: info | warn | alert. kind: edit | cut | note."""
    return {"t": round(float(t), 3), "end": None if end is None else round(float(end), 3), "label": label, "level": level, "kind": kind}


def result(score, conf, findings, events=None, metrics=None, **extra):
    r = {"score": clamp(score), "confidence": conf, "findings": findings, "events": events or []}
    if metrics is not None:
        r["metrics"] = metrics
    r.update(extra)
    return r


def mad(x):
    x = np.asarray(x, dtype=np.float64)
    return float(np.median(np.abs(x - np.median(x))))


def fmt_t(t):
    t = max(0.0, float(t))
    m, s = divmod(t, 60)
    return f"{int(m)}:{s:05.2f}"


def step_changes(series, k, min_delta, min_gap=None):
    """Find places where the level of `series` jumps and stays changed.

    Compares the median of the k samples before and after every position; returns [(index, delta)] for local maxima
    whose |delta| >= min_delta. min_gap suppresses neighbours (default k)."""
    x = np.asarray(series, dtype=np.float64)
    n, out = len(x), []
    if n < 2 * k + 1:
        return out
    d = np.zeros(n)
    for i in range(k, n - k + 1):
        d[i] = np.median(x[i:i + k]) - np.median(x[i - k:i])
    gap = min_gap or k
    order = np.argsort(-np.abs(d))
    taken = []
    for i in order:
        if abs(d[i]) < min_delta:
            break
        if all(abs(i - j) >= gap for j in taken):
            taken.append(int(i))
            out.append((int(i), float(d[i])))
    return sorted(out)


def downsample_max(values, times, n=400):
    """Shrink a series to at most n points (max within each bin) for the timeline chart."""
    v, t = np.asarray(values, dtype=np.float64), np.asarray(times, dtype=np.float64)
    if len(v) <= n:
        return [round(float(a), 2) for a in t], [round(float(a), 3) for a in v]
    edges = np.linspace(0, len(v), n + 1).astype(int)
    tv = [round(float(t[e0:e1].mean()), 2) for e0, e1 in zip(edges[:-1], edges[1:]) if e1 > e0]
    vv = [round(float(v[e0:e1].max()), 3) for e0, e1 in zip(edges[:-1], edges[1:]) if e1 > e0]
    return tv, vv


def band(score):
    return "good" if score < 30 else "info" if score < 50 else "warn" if score < 70 else "alert"
