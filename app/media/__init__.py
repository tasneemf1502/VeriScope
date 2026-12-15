"""Video and audio analysis orchestration: runs the checks, merges their timeline events into 'edit points',
adds a corroboration check, and fuses everything into one verdict."""
import io
import os

import numpy as np
from PIL import Image

from . import audio, ff, video
from .base import band, ev, finding, fmt_t, result
from ..engines import fuse
from ..utils import to_png

IMAGE_EXT = {"jpg", "jpeg", "png", "webp", "bmp", "gif"}
VIDEO_EXT = {"mp4", "mov", "m4v", "webm", "mkv", "avi", "3gp", "mpg", "mpeg", "flv", "wmv", "ts"}
AUDIO_EXT = {"mp3", "wav", "m4a", "aac", "ogg", "oga", "opus", "flac", "wma", "aiff", "aif", "amr"}
ALLOWED = IMAGE_EXT | VIDEO_EXT | AUDIO_EXT


def kind_of(path, filename):
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext in IMAGE_EXT:
        return "image"
    if not ff.available():
        raise RuntimeError("ffmpeg is not installed on this server, so video and audio cannot be analysed. Images still work.")
    pr = ff.probe(path)
    v = ff.video_stream(pr)
    if v and (ff.duration(pr) > 0.2 or ext in VIDEO_EXT):
        return "video"
    if ff.audio_stream(pr):
        return "audio"
    raise ValueError("No audio or video stream found in this file.")


def _run_engines(engines, ctx, progress, label_prefix="", factor_platform=False, done=0, total=1):
    out, events, series, visuals, vlabels = [], [], [], {}, {}
    for i, e in enumerate(engines):
        progress(f"{label_prefix}{e.NAME}", (done + i) / total)
        try:
            r = e.analyze(ctx)
        except Exception as ex:  # one failing check must not sink the case
            r = {"score": 0, "confidence": 0, "findings": [finding("info", f"Check could not run: {ex}")], "events": []}
        if ctx.get("platform") and e.RECODE:
            r["confidence"] = r["confidence"] * 0.5
        r.update(id=e.ID, name=label_prefix.replace(" · ", " · ") + e.NAME if label_prefix else e.NAME, weight=e.WEIGHT, explain=e.EXPLAIN)
        r["score"] = round(r["score"], 1)
        if e.ID not in ("v_frames", "v_synth", "a_synth", "metadata", "filecheck") and r["score"] >= 70 and r.get("confidence", 0) >= 0.5:
            r["decisive"] = True
        for x in r.pop("events", []):
            events.append({**x, "engine": e.ID, "engine_name": r["name"]})
        if "series" in r:
            series.append(r.pop("series"))
        for k, b in r.pop("_visuals", {}).items():
            visuals[k] = b
            r["has_visual"] = True
        vlabels.update(r.pop("_visual_labels", {}))
        out.append(r)
    return out, events, series, visuals, vlabels


def edit_points(events, window=0.6):
    """Merge nearby timeline events from different checks. More independent checks at one moment = stronger evidence."""
    pts = []
    for x in sorted(events, key=lambda e: e["t"]):
        if pts and x["t"] - pts[-1]["t0"] <= window:
            pts[-1]["items"].append(x)
        else:
            pts.append({"t0": x["t"], "items": [x]})
    out = []
    rank = {"alert": 3, "warn": 2, "info": 1}
    for p in pts:
        items = p["items"]
        flagged = {i["engine"] for i in items if i["kind"] != "cut" and i["level"] in ("warn", "alert")}
        cut = any(i["kind"] == "cut" for i in items)
        top = max(items, key=lambda i: (rank[i["level"]], i["kind"] != "cut"))
        agree = len(flagged) + (1 if cut and flagged else 0)   # a hard cut at the same moment counts as one more witness
        if agree >= 2:
            level = "alert"
        elif flagged:
            level = max((i["level"] for i in items if i["engine"] in flagged), key=rank.get)
        else:
            level = "info"
        ends = [i["end"] for i in items if i.get("end")]
        out.append({"t": round(min(i["t"] for i in items), 2), "end": round(max(ends), 2) if ends else None, "level": level,
                    "kind": "cut" if cut and not flagged else "edit" if flagged else "note", "title": top["label"], "agree": agree,
                    "items": [{"engine": i["engine_name"], "label": i["label"], "level": i["level"]} for i in items]})
    return out


def _corroboration(points, prefix):
    strong = [p for p in points if p["kind"] == "edit"]
    f, score = [], 3
    n = max([p["agree"] for p in strong] or [0])
    if strong:
        best = max(strong, key=lambda p: (p["agree"], p["level"] == "alert"))
        score = {1: 45 if best["level"] == "alert" else 28, 2: 70, 3: 86}.get(min(n, 3), 86 if n > 3 else 3)
        score += min(10, 4 * (sum(1 for p in strong if p["agree"] >= 2) - 1)) if n >= 2 else 0
        for p in strong[:6]:
            f.append(finding("alert" if p["agree"] >= 2 else "warn",
                             f"At {fmt_t(p['t'])}: {p['agree']} independent check(s) flag this moment ({'; '.join(sorted({i['engine'] for i in p['items'] if i['level'] != 'info' or True}))})."))
    else:
        f.append(finding("good", "No moment in the file was flagged by any check."))
    f.append(finding("info", "Several independent checks agreeing on one timestamp is much stronger evidence than any single check."))
    return result(score, 0.75, f, metrics={"edit_points": len(strong), "corroborated": sum(1 for p in strong if p["agree"] >= 2)})


def _hash64(vals):
    v = np.asarray(vals, dtype=np.float64).ravel()[:64]
    v = np.pad(v, (0, 64 - len(v)))
    bits = "".join("1" if a > np.median(v) else "0" for a in v)
    return "%016x" % int(bits, 2)


def _thumb(path, points, visuals, limit=10):
    sel = [p for p in points if p["kind"] != "note"][:limit]
    pngs = ff.frames_at(path, [p["t"] + 0.02 for p in sel], 320)
    for i, (p, b) in enumerate(zip(sel, pngs)):
        if b:
            visuals[f"ev{i}"] = b
            p["thumb"] = f"ev{i}"


def analyze_video(path, filename, progress, platform=None):
    pr = ff.probe(path)
    ctx = video.prepare(path, filename, pr, lambda m: progress(m, 0.05), platform)
    if len(ctx["tiny"]) < 3:
        raise ValueError("Could not decode enough video frames to analyse.")
    au = ff.audio_stream(pr)
    nv, na = len(video.REG), len(audio.TRACK_ENGINES) if au else 0
    total = nv + na + 2
    res, events, series, visuals, vlabels = _run_engines(video.REG, ctx, progress, "", done=0, total=total)
    if au:
        progress("Decoding the soundtrack", 0.55)
        actx = audio.prepare(path, filename, pr, platform, limit=ctx["dur"])
        actx["ai_markers"] = ctx.get("ai_markers", [])
        if len(actx["x"]) > actx["sr"] * 2:
            r2, e2, s2, v2, l2 = _run_engines(audio.TRACK_ENGINES, actx, progress, "Audio · ", done=nv, total=total)
            res += r2
            events += e2
            series += s2
            series.append(audio.loudness_series(actx["x"], actx["sr"]))
    points = edit_points(events)
    progress("Cross-checking all checks", 0.92)
    co = _corroboration(points, "")
    co.update(id="v_edits", name="Edit-Point Corroboration", weight=1.6, explain=dict(
        does="It lines up the timestamps flagged by all the other checks (picture, structure and sound) and rewards moments where several independent checks agree.",
        good="No moment in the video was flagged by any check.",
        info="One check flagged a moment. That alone is only a lead.",
        bad="Several independent checks flagged the same moments. That is the strongest evidence this tool can give that something was cut, joined or replaced there.",
        limit="Two checks can agree by accident, especially at normal scene cuts. Always watch the flagged moment yourself."), score=round(co["score"], 1))
    res.append(co)
    fused = fuse(res)
    progress("Making thumbnails", 0.96)
    _thumb(path, points, visuals)
    mid = ctx["samples"][len(ctx["samples"]) // 2][1] if ctx["samples"] else Image.new("RGB", (320, 180))
    visuals["original"] = to_png(mid)
    from ..utils import phash
    vs = ctx["vs"] or {}
    mot_t, mot_v = ff_series(ctx)
    series.insert(0, {"id": "motion", "label": "Frame-to-frame change", "t": mot_t, "v": mot_v})
    vlist = [{"id": k, "label": vlabels.get(k, k), "overlay": False} for k in visuals if k == "v_frames"]
    return {**fused, "engines": res, "size": [vs.get("width", 0), vs.get("height", 0)], "format": f"{vs.get('codec_name', '?')} / {pr['format'].get('format_name', '?')}",
            "media_type": "video", "duration": round(ctx["full_dur"], 2), "analysed_seconds": round(ctx["dur"], 2), "truncated": ctx["truncated"],
            "has_audio": bool(au), "fps": round(ctx["fps"], 2) if ctx["fps"] else None,
            "timeline": {"duration": round(ctx["dur"], 2), "series": series, "events": [{k: v for k, v in e.items() if k != "engine_name"} for e in events]},
            "edit_points": points, "visual_list": vlist, "phash": phash(mid), "platform": platform}, visuals


def ff_series(ctx):
    from .base import downsample_max
    return downsample_max(ctx["motion"], ctx["ft"][: len(ctx["motion"])], 400)


def analyze_audio(path, filename, progress, platform=None):
    pr = ff.probe(path)
    progress("Decoding the audio", 0.05)
    ctx = audio.prepare(path, filename, pr, platform)
    if len(ctx["x"]) < ctx["sr"]:
        raise ValueError("Could not decode enough audio to analyse (under 1 second).")
    total = len(audio.REG) + 2
    res, events, series, visuals, _ = _run_engines(audio.REG, ctx, progress, "", done=0, total=total)
    series.insert(0, audio.loudness_series(ctx["x"], ctx["sr"]))
    points = edit_points(events)
    co = _corroboration(points, "")
    co.update(id="a_edits", name="Edit-Point Corroboration", weight=1.6, explain=dict(
        does="It lines up the timestamps flagged by all the other audio checks and rewards moments where several independent checks agree.",
        good="No moment in the recording was flagged by any check.",
        info="One check flagged a moment. That alone is only a lead.",
        bad="Several independent checks flagged the same moments. That is the strongest evidence this tool can give that something was cut, joined or pasted there.",
        limit="Two checks can agree by accident. Always listen to the flagged moment yourself."), score=round(co["score"], 1))
    res.append(co)
    fused = fuse(res)
    progress("Drawing the spectrogram", 0.95)
    visuals["original"] = audio.spectrogram_png(ctx["x"], ctx["sr"])
    S = audio.stft_mag(ctx["x"][: ctx["sr"] * 60])
    B = audio._bands(S, 8)
    ph = _hash64([B[a:b].mean(axis=0) for a, b in zip(np.linspace(0, len(B), 9).astype(int)[:-1], np.linspace(0, len(B), 9).astype(int)[1:])])
    st = ff.audio_stream(pr) or {}
    return {**fused, "engines": res, "size": [0, 0], "format": f"{st.get('codec_name', '?')} / {pr['format'].get('format_name', '?')}", "media_type": "audio",
            "duration": round(ctx["full_dur"] or ctx["dur"], 2), "analysed_seconds": round(ctx["dur"], 2), "truncated": ctx["truncated"],
            "timeline": {"duration": round(ctx["dur"], 2), "series": series, "events": [{k: v for k, v in e.items() if k != "engine_name"} for e in events]},
            "edit_points": points, "visual_list": [], "phash": ph, "platform": platform}, visuals
