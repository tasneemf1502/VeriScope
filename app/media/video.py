"""Video forensics: 9 checks that look for cuts, splices, re-encoding, replaced footage and generator markers.

Every check reads the same prepared context (container facts, per-frame table, tiny decoded frames, sample frames)
and returns the shared result shape plus timeline events with exact timestamps."""
import io
import math
import mmap
import os
import re
import time

import numpy as np
from PIL import Image

from . import ff, mp4
from .base import band, downsample_max, engine, ev, finding, fmt_t, mad, result, step_changes
from ..engines import copymove, ela, noise as noise_eng, synthetic
from ..utils import clamp, heat_image, to_png

REG = []

EDITORS = [("adobe premiere", "Adobe Premiere"), ("after effects", "After Effects"), ("capcut", "CapCut"), ("davinci resolve", "DaVinci Resolve"),
           ("final cut", "Final Cut Pro"), ("imovie", "iMovie"), ("filmora", "Filmora"), ("kinemaster", "KineMaster"), ("inshot", "InShot"),
           ("vegas pro", "Vegas Pro"), ("camtasia", "Camtasia"), ("kdenlive", "Kdenlive"), ("shotcut", "Shotcut"), ("openshot", "OpenShot"),
           ("lumafusion", "LumaFusion"), ("clipchamp", "Clipchamp"), ("handbrake", "HandBrake"), ("avidemux", "Avidemux"), ("movavi", "Movavi"),
           ("powerdirector", "PowerDirector"), ("videoleap", "Videoleap"), ("alight motion", "Alight Motion"), ("wondershare", "Wondershare"),
           ("blackmagic", "Blackmagic"), ("vn video", "VN Video Editor")]
AI_GEN = ["sora", "runway", "pika", "kling", "dream machine", "veo", "synthesia", "heygen", "d-id", "stable video", "animatediff",
          "hailuo", "minimax", "wan2", "gen-2", "gen-3", "text-to-video", "ai generated", "ai-generated", "made with ai"]
PROVENANCE_RE = re.compile(rb"jumb.{0,64}c2pa|contentcredentials|trainedalgorithmicmedia", re.S | re.I)
X264_RE = re.compile(rb"x26[45] - core \d+[^\x00]{0,400}|x265 \(build[^\x00]{0,200}")


def _tag_text(pr):
    parts = []
    for blob in [pr.get("format", {})] + pr.get("streams", []):
        for k, v in (blob.get("tags") or {}).items():
            parts.append(f"{k}={v}")
    return " ".join(parts).lower()


def scan_bytes(path):
    """One pass over the file: encoder signatures (x264 SEI), provenance markers, editor names near the head/tail."""
    out = {"sei": [], "prov": False, "editors": set()}
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        mm = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
        try:
            seen = set()
            for m in X264_RE.finditer(mm):
                txt = m.group(0).decode("latin-1")
                if txt not in seen:
                    seen.add(txt)
                    out["sei"].append((m.start(), txt))
                if len(out["sei"]) >= 12:
                    break
            out["prov"] = bool(PROVENANCE_RE.search(mm[: 8 * 1024 * 1024]) or (size > 8 * 1024 * 1024 and PROVENANCE_RE.search(mm[-4 * 1024 * 1024:])))
            blob = (bytes(mm[:2 * 1024 * 1024]) + bytes(mm[-2 * 1024 * 1024:])).lower() if size > 4 * 1024 * 1024 else bytes(mm).lower()
            for needle, name in EDITORS:
                if needle.encode() in blob:
                    out["editors"].add(name)
        finally:
            mm.close()
    return out


def _time_at_pos(frames, pos):
    for fr in frames:
        if fr["pos"] >= pos and fr["t"] is not None:
            return fr["t"]
    return None


# ---------------------------------------------------------------- preparation
def prepare(path, filename, pr, progress=lambda *_: None, platform=None):
    vs, au = ff.video_stream(pr), ff.audio_stream(pr)
    full = ff.duration(pr)
    dur = min(full, ff.MAX_VIDEO_S) if full else ff.MAX_VIDEO_S
    ctx = {"path": path, "filename": filename, "ext": filename.rsplit(".", 1)[-1].lower() if "." in filename else "", "probe": pr, "vs": vs, "au": au,
           "full_dur": full, "dur": dur, "truncated": bool(full and full > dur + 0.5), "platform": platform, "size": os.path.getsize(path)}
    progress("Reading the file structure")
    ctx["mp4"] = None
    try:
        ctx["mp4"] = mp4.parse(path)
    except Exception:
        pass
    ctx["scan"] = scan_bytes(path)
    progress("Reading frame timing")
    ctx["frames"] = ff.frame_table(path, dur + 1)
    progress("Decoding every frame (small copy)")
    tiny = ff.decode_tiny(path, dur + 0.05)
    n = len(tiny)
    ts = np.array([f["t"] if f["t"] is not None else np.nan for f in ctx["frames"]][:n], dtype=np.float64)
    if len(ts) < n or np.isnan(ts).any():
        fps = ff.fnum((vs or {}).get("avg_frame_rate", "0").split("/")[0], 0) / max(1, ff.fnum((vs or {}).get("avg_frame_rate", "1/1").split("/")[-1], 1))
        ts = np.arange(n) / (fps or 25.0)
    ctx["tiny"], ctx["ft"] = tiny, ts
    # motion: mean absolute change between consecutive frames; changed: share of pixels that changed a lot
    t16 = tiny.astype(np.int16)
    diff = np.abs(np.diff(t16, axis=0)) if n > 1 else np.zeros((0, ff.TINY_H, ff.TINY_W), np.int16)
    motion = np.concatenate([[0.0], diff.mean(axis=(1, 2))]) if n > 1 else np.zeros(n)
    changed = np.concatenate([[0.0], (diff > 25).mean(axis=(1, 2))]) if n > 1 else np.zeros(n)
    ctx["motion"], ctx["changed"] = motion, changed
    ctx["cuts"] = _find_cuts(motion, changed)
    progress("Sampling colour frames")
    samples = ff.sample_frames(path, dur, 24 if dur > 20 else 16)
    ctx["samples"] = [(t, Image.open(io.BytesIO(b)).convert("RGB")) for t, b in samples]
    ctx["fps"] = (n / (ts[-1] - ts[0])) if n > 2 and ts[-1] > ts[0] else None
    return ctx


def _find_cuts(motion, changed):
    """Hard cuts = a spike in frame difference that is far above both neighbours and changes most of the picture."""
    n, cuts = len(motion), []
    for i in range(2, n):
        lo, hi = max(1, i - 4), min(n, i + 5)
        nb = np.concatenate([motion[lo:i], motion[i + 1:hi]])
        local = max(1.0, float(np.median(nb))) if len(nb) else 1.0
        peak = motion[i] >= max(12.0, 4.0 * local) and changed[i] >= 0.30
        if peak and motion[i] >= motion[i - 1] and (i + 1 >= n or motion[i] >= motion[i + 1]):
            cuts.append(i)
    return cuts


# ---------------------------------------------------------------- 1. metadata
@engine(REG, "metadata", "Video Metadata Forensics", 1.1,
        does="It reads the hidden information stored inside the video file: camera make and model, dates, the program that exported it, and editing-software names.",
        good="The file information looks like a normal recording, so nothing here points to editing.",
        info="Some information is missing or generic. That is common for videos that went through chat apps or social media.",
        bad="The file carries the name of an editing program or its dates disagree, so it was probably edited and exported, not a straight camera clip.",
        limit="Metadata is easy to remove or fake, and every platform rewrites it. Missing data is a weak clue and present data is only a claim.", recode=True)
def vmeta(ctx):
    pr, f, table = ctx["probe"], [], {}
    fmt = pr.get("format", {})
    tags = {k.lower(): str(v) for k, v in (fmt.get("tags") or {}).items()}
    table["Container"] = f"{fmt.get('format_name', '?')} · {ff.fnum(fmt.get('size'), 0) / 1e6:.1f} MB · {ff.duration(pr):.2f} s"
    for i, s in enumerate(pr.get("streams", [])):
        if s.get("codec_type") == "video":
            table[f"Video {i}"] = f"{s.get('codec_name')} {s.get('profile', '')} {s.get('width')}x{s.get('height')} · {s.get('avg_frame_rate')} fps · {s.get('pix_fmt', '')}"
        elif s.get("codec_type") == "audio":
            table[f"Audio {i}"] = f"{s.get('codec_name')} · {s.get('sample_rate')} Hz · {s.get('channels')} ch"
        for k, v in (s.get("tags") or {}).items():
            if k.lower() in ("handler_name", "encoder", "vendor_id"):
                table[f"Stream {i} {k}"] = str(v)[:120]
    for k, v in tags.items():
        table[k] = v[:160]
    mk = tags.get("com.apple.quicktime.make") or tags.get("make")
    md = tags.get("com.apple.quicktime.model") or tags.get("model")
    if mk:
        table["Make"] = mk
    if md:
        table["Model"] = md
    ct = tags.get("creation_time") or tags.get("com.apple.quicktime.creationdate")
    if ct:
        table["DateTimeOriginal"] = re.sub(r"[T ]", " ", ct[:19]).replace("-", ":", 2) if len(ct) >= 19 else ct
    enc = tags.get("encoder") or tags.get("com.apple.quicktime.software") or tags.get("software")
    if enc:
        table["Software"] = enc
    text = _tag_text(pr)
    found = sorted({name for needle, name in EDITORS if needle in text} | ctx["scan"]["editors"])
    ai = sorted({t for t in AI_GEN if re.search(r"(?<![a-z])" + re.escape(t) + r"(?![a-z])", text)}) + (["C2PA / content credentials"] if ctx["scan"]["prov"] else [])
    ctx["ai_markers"] = ai
    score = 8
    if found:
        score = 60
        f.append(finding("warn", f"Editing or export software named in the file: {', '.join(found)}."))
    if enc and re.search(r"lavf|libav|ffmpeg", enc, re.I) and not found:
        score = max(score, 18)
        f.append(finding("info", f"Written by an ffmpeg-based tool ({enc}). Many editors, converters and websites use it, so it only shows the file was processed."))
    if not ct:
        score = max(score, 22)
        f.append(finding("info", "No creation time stored. Cameras write one; converters and platforms often remove it."))
    else:
        try:
            when = time.mktime(time.strptime(ct[:19].replace("T", " "), "%Y-%m-%d %H:%M:%S"))
            if when > time.time() + 86400:
                score = max(score, 45)
                f.append(finding("warn", f"Creation time {ct[:19]} is in the future."))
        except ValueError:
            pass
    if mk or md:
        f.append(finding("good", f"Camera / device recorded: {(mk or '')} {(md or '')}".strip()))
    if "location" in tags or "com.apple.quicktime.location.iso6709" in tags:
        f.append(finding("info", "GPS location is stored in the file."))
    mv = (ctx["mp4"] or {}).get("mvhd") or {}
    if mv.get("created") and mv.get("modified") and mv["created"] != mv["modified"]:
        score += 12
        f.append(finding("warn", f"File was modified after it was created ({mv['created']} then {mv['modified']})."))
    if ctx["platform"]:
        f.append(finding("info", f"This copy came from {ctx['platform']}, which rewrites metadata on upload, so this check is weak."))
    if not f:
        f.append(finding("good", "Metadata is present and unremarkable."))
    return result(score, 0.6, f, metrics={"fields": len(table), "ai_markers": len(ai), "editor_markers": len(found)}, table=table)


# ---------------------------------------------------------------- 2. structure
@engine(REG, "filecheck", "Container & Stream Structure", 1.2,
        does="It opens the video container and checks how the file was assembled: edit lists, repeated encoder signatures, mixed frame sizes, mismatched track lengths and leftover bytes.",
        good="The file is built like a single clean recording or export.",
        info="The structure is slightly unusual, for example a variable frame rate. This also happens with phone recordings and social media files.",
        bad="The file was assembled from more than one piece (several encoder signatures, edit segments or frame sizes), which is typical of cut and joined videos.",
        limit="Only MP4 and MOV containers can be opened this deeply. Re-encoding the whole file hides most of these traces.", recode=True)
def vstruct(ctx):
    pr, frames, f, ev_, score = ctx["probe"], ctx["frames"], [], [], 0
    fmt, m = pr.get("format", {}), ctx["mp4"]
    vs, au = ctx["vs"], ctx["au"]
    metrics = {"real_format": fmt.get("format_name", "?"), "trailing_bytes": 0, "jpeg_quality": None}
    names = {"mp4": {"mov", "mp4", "m4a", "3gp", "3g2", "mj2"}, "matroska": {"mkv", "webm"}, "avi": {"avi"}, "mpegts": {"ts", "mts", "m2ts"}, "flv": {"flv"}}
    fam = next((k for k in names if k in fmt.get("format_name", "")), None)
    if fam and ctx["ext"] and ctx["ext"] not in names[fam]:
        score = max(score, 40)
        f.append(finding("warn", f"File is named .{ctx['ext']} but the container is really {fmt.get('format_name')}. It was renamed or converted."))
    # 1) edit lists (cuts made without re-encoding)
    if m:
        mts = (m["mvhd"] or {}).get("timescale") or 1000
        for ti, t in enumerate(m["tracks"]):
            real = [e for e in t["edits"] if e["media_time"] >= 0]
            if len(real) > 1:
                score = max(score, 62)
                f.append(finding("alert", f"Track {ti} ({t.get('handler') or '?'}) is played from {len(real)} separate pieces of the stored media (edit list). The video was trimmed or rearranged without re-encoding."))
                acc = 0.0
                for e in t["edits"][:-1]:
                    acc += e["duration"] / mts
                    ev_.append(ev(acc, "Edit-list boundary: playback jumps to a different part of the stored media", "alert"))
        if m.get("mdat_count", 1) > 1 or m.get("moov_count", 1) > 1:
            score = max(score, 55)
            f.append(finding("alert", f"The file holds {m['mdat_count']} media blocks and {m['moov_count']} index blocks. Normal files have one of each, so data was appended or joined."))
        if m.get("broken_tail", 0) > 16:
            score = max(score, 35)
            metrics["trailing_bytes"] = m["broken_tail"]
            f.append(finding("warn", f"{m['broken_tail']} bytes at the end of the file could not be read as part of the container."))
        mv = m["mvhd"] or {}
        for ti, t in enumerate(m["tracks"]):
            md = t.get("mdhd") or {}
            if md.get("created") and mv.get("created") and md["created"][:10] != mv["created"][:10]:
                score = max(score, 40)
                f.append(finding("warn", f"Track {ti} was created on a different day ({md['created'][:10]}) than the movie ({mv['created'][:10]}): parts were taken from another file."))
        if not any(x["level"] in ("alert", "warn") for x in f):
            f.append(finding("good", "Edit lists, media blocks and timestamps look like one clean file."))
    else:
        f.append(finding("info", f"Deep container checks are only available for MP4/MOV; this file is {fmt.get('format_name')}."))
    # 2) several encoder signatures = several encodes joined
    sei = ctx["scan"]["sei"]
    opts = {re.sub(r"\s+", " ", t.split("options:")[-1]).strip() for _, t in sei}
    if len(sei) > 1 and len(opts) > 1:
        score = max(score, 68)
        f.append(finding("alert", f"{len(opts)} different x264/x265 encoder signatures are embedded in the video stream. Clips encoded separately were joined without re-encoding."))
        for off, _ in sei[1:]:
            t = _time_at_pos(frames, off)
            if t is not None:
                ev_.append(ev(t, "A second encoder signature starts here (stream joined from another clip)", "alert"))
    elif sei:
        f.append(finding("good", "One encoder signature in the whole stream."))
    # 3) frame-size changes inside the stream
    sizes = []
    for fr in frames:
        k = (fr["w"], fr["h"])
        if not sizes or sizes[-1][0] != k:
            sizes.append((k, fr["t"]))
    if len(sizes) > 1:
        score = max(score, 66)
        f.append(finding("alert", f"The picture size changes inside the video: {', '.join(f'{a}x{b}' for (a, b), _ in sizes[:4])}. Footage from different sources was joined."))
        for (_, t) in sizes[1:4]:
            if t is not None:
                ev_.append(ev(t, "Frame size changes here", "alert"))
    # 4) track lengths and counts
    dv, da = ff.fnum((vs or {}).get("duration")), ff.fnum((au or {}).get("duration"))
    if dv and da and abs(dv - da) > 0.4 and not ctx["truncated"]:
        score = max(score, 30)
        f.append(finding("warn", f"Video track is {dv:.2f} s but audio track is {da:.2f} s long. Trimming or joining often leaves this gap."))
    nb = int(ff.fnum((vs or {}).get("nb_frames"), 0) or 0)
    if nb and not ctx["truncated"] and abs(nb - len(frames)) > 2:
        score = max(score, 30)
        f.append(finding("warn", f"Container says {nb} frames but {len(frames)} can be decoded."))
    r_, a_ = (vs or {}).get("r_frame_rate", "0/1"), (vs or {}).get("avg_frame_rate", "0/1")
    try:
        rr = eval_ratio(r_)
        aa = eval_ratio(a_)
        if rr and aa and abs(rr - aa) / rr > 0.02:
            score = max(score, 15)
            f.append(finding("info", f"Variable frame rate (nominal {rr:.2f}, actual {aa:.2f}). Phone recordings and screen captures do this too."))
    except Exception:
        pass
    if not f:
        f.append(finding("good", "No structural irregularities found."))
    metrics.update(edit_segments=sum(max(0, len([e for e in t['edits'] if e['media_time'] >= 0]) - 1) for t in (m or {"tracks": []})["tracks"]),
                   encoder_signatures=len(opts), frame_sizes=len(sizes))
    return result(score, 0.8 if m else 0.5, f, ev_, metrics)


def eval_ratio(s):
    a, b = str(s).split("/")
    return float(a) / float(b) if float(b) else 0.0


# ---------------------------------------------------------------- 3. timing
@engine(REG, "v_timing", "Frame Timing Continuity", 1.0,
        does="It reads the timestamp of every frame and looks for jumps, repeated times or frames that go backwards.",
        good="Frames arrive at an even pace with no missing stretches.",
        info="The frame pace is uneven. Variable frame rate recordings do this without any editing.",
        bad="Time jumps forward or repeats in places, which happens when frames are removed, inserted or pieces are joined.",
        limit="Phone videos and screen recordings are naturally uneven, and re-exporting resets timestamps, hiding old cuts.", recode=True)
def vtiming(ctx):
    ts = np.array([fr["t"] for fr in ctx["frames"] if fr["t"] is not None], dtype=np.float64)
    if len(ts) < 12:
        return result(0, 0.1, [finding("info", "Too few frames to check timing.")])
    dt = np.diff(ts)
    med = float(np.median(dt[dt > 0])) if (dt > 0).any() else 0
    if med <= 0:
        return result(0, 0.1, [finding("info", "Frame timestamps are unusable.")])
    cfr = float(np.mean(np.abs(dt - med) < 0.12 * med))
    f, ev_, score = [], [], 0
    thr = 1.6 if cfr > 0.9 else 3.0
    gaps = [(float(ts[i + 1]), float(dt[i])) for i in range(len(dt)) if dt[i] > thr * med]
    back = int((dt < 0).sum())
    dupt = int((dt == 0).sum())
    f.append(finding("info", f"Median frame step {med * 1000:.1f} ms ({1 / med:.2f} fps); {cfr * 100:.0f}% of steps are perfectly regular."))
    if gaps:
        score = 30 + min(45, 12 * len(gaps))
        miss = sum(g / med - 1 for _, g in gaps)
        f.append(finding("alert" if cfr > 0.9 else "warn", f"{len(gaps)} timestamp jump(s), about {miss:.0f} frame(s) missing in total. First at {fmt_t(gaps[0][0])}."))
        for t, g in gaps[:12]:
            ev_.append(ev(t - g, f"Time jumps {g * 1000:.0f} ms here (about {g / med - 1:.0f} frames missing)", "warn" if cfr <= 0.9 else "alert"))
    if back or dupt:
        score = max(score, 45)
        f.append(finding("warn", f"{back} frame(s) go backwards in time and {dupt} share a timestamp with another frame."))
    if not gaps and not back and not dupt:
        f.append(finding("good", "No missing stretches, repeats or backwards jumps."))
    return result(score, 0.7 if cfr > 0.9 else 0.4, f, ev_, {"median_step_ms": round(med * 1000, 2), "regular_pct": round(cfr * 100, 1), "gaps": len(gaps)})


# ---------------------------------------------------------------- 4. GOP
@engine(REG, "v_gop", "Encoding Structure (GOP)", 1.0,
        does="It studies how the video is compressed in groups of frames (keyframe spacing and frame-type pattern) and looks for places where the pattern suddenly changes.",
        good="The compression pattern stays the same from start to end.",
        info="The pattern varies a little, which normal encoders do at scene changes.",
        bad="The compression pattern changes in the middle, or a keyframe appears where no scene change happens. That is what a joined or trimmed file looks like.",
        limit="A video re-encoded as a whole gets one uniform pattern and hides these traces.", recode=True)
def vgop(ctx):
    fr = ctx["frames"]
    if len(fr) < 30:
        return result(0, 0.1, [finding("info", "Too short for a structure check.")])
    keys = [i for i, x in enumerate(fr) if x["key"] or x["type"] == "I"]
    if len(keys) < 3:
        return result(8, 0.35, [finding("info", f"Only {len(keys)} keyframe(s); too few groups to compare.")], metrics={"keyframes": len(keys)})
    lens = np.diff(keys + [len(fr)])
    mode = int(np.bincount(lens[:-1]).argmax()) if len(lens) > 1 else int(lens[0])
    cutset = set()
    for c in ctx["cuts"]:
        cutset.update(range(c - 2, c + 3))
    f, ev_, score = [], [], 0
    odd = [(keys[i + 1], int(lens[i])) for i in range(len(lens) - 1) if lens[i] < 0.5 * mode and mode >= 12 and keys[i + 1] not in cutset]
    if odd:
        score = 28 + min(40, 14 * len(odd))
        f.append(finding("warn", f"{len(odd)} keyframe(s) start a group early ({', '.join(str(l) for _, l in odd[:4])} frames instead of {mode}) without a scene change. A joined or trimmed stream restarts its groups like this."))
        for idx, l in odd[:10]:
            if fr[idx]["t"] is not None:
                ev_.append(ev(fr[idx]["t"], f"Keyframe restarts the group early ({l} frames instead of {mode})", "warn"))
    # frame-type pattern per group
    sig = []
    for a, b in zip(keys, keys[1:] + [len(fr)]):
        types = "".join(x["type"] for x in fr[a:b])
        runs = re.findall(r"B+", types)
        sig.append((max((len(r) for r in runs), default=0), "P" in types))
    if len(sig) >= 6:
        best = None
        for k in range(3, len(sig) - 2):
            L, R = sig[:k], sig[k:]
            hl = max(set(L), key=L.count)
            hr = max(set(R), key=R.count)
            if hl != hr and L.count(hl) / len(L) >= 0.9 and R.count(hr) / len(R) >= 0.9:
                best = (k, hl, hr)
                break
        if best:
            k = best[0]
            score = max(score, 64)
            t = fr[keys[k]]["t"]
            f.append(finding("alert", f"The frame-type pattern changes at {fmt_t(t or 0)}: B-frames in a row {best[1][0]} before, {best[2][0]} after. Two clips encoded differently were joined here."))
            ev_.append(ev(t or 0, "Encoding pattern changes: the second part was compressed differently", "alert"))
    if not f:
        f.append(finding("good", f"Keyframes are spaced {mode} frames apart with one steady pattern."))
    return result(score, 0.65, f, ev_, {"keyframes": len(keys), "typical_gop": mode, "early_keyframes": len(odd)})


# ---------------------------------------------------------------- 5. cuts
@engine(REG, "v_cuts", "Hard-Cut Detection", 0.8,
        does="It compares every frame with the next one and marks instants where the whole picture changes at once (a cut).",
        good="The clip plays as one continuous take with no cuts.",
        info="A few cuts were found. That is normal for produced videos and only a clue for a clip that claims to be one recording.",
        bad="Several hard cuts were found. If this video is presented as one continuous recording, it was cut together.",
        limit="Cuts are normal in films, news and vlogs. Fades and dissolves are not detected. The check cannot tell if a cut is honest.")
def vcuts(ctx):
    cuts, ft = ctx["cuts"], ctx["ft"]
    dur = max(ctx["dur"], 1)
    f, ev_ = [], []
    n = len(cuts)
    for c in cuts[:60]:
        ev_.append(ev(ft[c], "Hard cut: the whole picture changes in one frame", "info", kind="cut"))
    if n == 0:
        f.append(finding("good", "No hard cuts: the video plays as one continuous take."))
        score = 4
    else:
        score = min(55, 18 + 8 * n)
        f.append(finding("warn" if n >= 3 else "info", f"{n} hard cut(s) found, at {', '.join(fmt_t(ft[c]) for c in cuts[:6])}{' …' if n > 6 else ''}. About {n / dur * 60:.1f} per minute."))
        f.append(finding("info", "Cuts are normal in edited content. They matter when the video is supposed to be a single unbroken recording."))
    return result(score, 0.55, f, ev_, {"cuts": n, "cuts_per_min": round(n / dur * 60, 2)})


# ---------------------------------------------------------------- 6. duplicates / freezes
@engine(REG, "v_dup", "Duplicate & Frozen Frames", 0.9,
        does="It looks for frames that are exact copies of the previous one, and for stretches where the picture freezes while the rest of the clip moves.",
        good="No suspicious repeated or frozen frames.",
        info="Some repeated frames exist. Frame-rate conversion and static scenes cause this.",
        bad="Frames repeat in an irregular way or the picture freezes mid-clip. Footage may have been slowed, patched or replaced with a still.",
        limit="Slideshows, screen recordings and video calls freeze naturally. Frame-rate conversion repeats frames in a regular pattern, which is harmless.")
def vdup(ctx):
    mo, ft = ctx["motion"], ctx["ft"]
    n = len(mo)
    if n < 20:
        return result(0, 0.1, [finding("info", "Too few frames.")])
    dup = mo < 0.12
    dup[0] = False
    static = float(dup.mean())
    fz = mo < 0.12    # frozen = exact repeats (a slow camera pan is never this still)
    fz[0] = False

    # a keyframe refresh inside a freeze shows as one low-motion frame: bridge single gaps that are still nearly still
    for i in range(1, n - 1):
        if not fz[i] and mo[i] < 1.0 and fz[i - 1] and fz[i + 1]:
            fz[i] = True

    def runs_of(mask):
        out, i = [], 1
        while i < n:
            if mask[i]:
                j = i
                while j < n and mask[j]:
                    j += 1
                out.append((i, j - i))
                i = j
            else:
                i += 1
        return out
    fps = ctx["fps"] or 25
    busy = lambda a, b: float(np.median(mo[max(0, a):max(a + 1, b)])) > 1.0
    def abrupt(a):   # a real freeze starts suddenly; a camera that slows to a stop decays gradually
        pre, before = float(np.median(mo[max(0, a - 3):a])), float(np.median(mo[max(0, a - 15):max(1, a - 3)]))
        return pre > 1.0 and pre > 0.5 * before
    freezes = [(a, ln) for a, ln in runs_of(fz) if ln / fps >= 0.5 and busy(a - 12, a) and abrupt(a)]
    singles = [a for a, ln in runs_of(dup) if ln <= 2 and busy(a - 6, a) and busy(a + 1, a + 7)]
    cutset = set(ctx["cuts"])
    f, ev_, score = [], [], 0
    reg = 0.0
    if len(singles) >= 4:
        sp = np.diff(singles)
        reg = float(np.mean(np.abs(sp - np.median(sp)) <= 1))
    f.append(finding("info", f"{int(dup.sum())} of {n} frames ({static * 100:.1f}%) repeat the previous frame exactly."))
    if len(singles) >= 4 and reg >= 0.8:
        f.append(finding("good", f"The repeats come at a regular rhythm (every ~{np.median(np.diff(singles)):.0f} frames): typical frame-rate conversion, not editing."))
    elif len(singles) >= 8:
        score = max(score, 25 + min(40, 6 * len(singles)))
        f.append(finding("warn", f"{len(singles)} isolated repeated frames at irregular intervals while the picture was moving. Frames may have been duplicated to stretch or patch the clip."))
        for a in singles[:8]:
            ev_.append(ev(ft[a], "Repeated frame (irregular pattern)", "warn"))
    for a, ln in freezes[:6]:
        end = a + ln
        jump = any(abs(c - end) <= 3 for c in cutset) or (end < n and mo[min(n - 1, end)] > 6 * max(1.0, float(np.median(mo[max(0, a - 12):a]))))
        score = max(score, 78 if jump else 55)
        f.append(finding("alert", f"Picture freezes for {ln / fps:.1f} s at {fmt_t(ft[a])} while the clip was moving before it" + (", then the footage jumps ahead: a stretch was held or patched." if jump else ".")))
        ev_.append(ev(ft[a], f"Picture freezes for {ln / fps:.1f} s" + (" then jumps ahead" if jump else ""), "alert", end=ft[min(n - 1, end)]))
    if static > 0.5:
        f.append(finding("info", "More than half of the frames are static, so this check is less reliable here."))
    if score == 0:
        f.append(finding("good", "No suspicious repeated or frozen frames."))
    return result(score, 0.35 if static > 0.5 else 0.6, f, ev_, {"duplicate_frames": int(dup.sum()), "freezes": len(freezes), "static_pct": round(static * 100, 1)})


# ---------------------------------------------------------------- 7. noise / source consistency
def _sigma(img):
    g = np.asarray(img.convert("L"), dtype=np.float64)
    c = (g[:-2, :-2] - 2 * g[:-2, 1:-1] + g[:-2, 2:] - 2 * g[1:-1, :-2] + 4 * g[1:-1, 1:-1] - 2 * g[1:-1, 2:] + g[2:, :-2] - 2 * g[2:, 1:-1] + g[2:, 2:])
    return float(np.median(np.abs(c)) / (0.6745 * 6))


@engine(REG, "v_noise", "Source & Noise Consistency", 1.1,
        does="It measures the fine grain (sensor noise) of frames across the whole clip and on both sides of every cut. Footage from different cameras has different grain.",
        good="The fine grain is consistent, so the footage looks like it came from one source.",
        info="The grain varies a little, which lighting changes and compression can cause.",
        bad="The grain level jumps at a cut or in the middle of a shot, so part of the video may come from a different camera, file or edit.",
        limit="Heavy compression and filters wash out noise. Different scenes can have different noise without any editing.")
def vnoise(ctx):
    smp = ctx["samples"]
    if len(smp) < 6:
        return result(0, 0.1, [finding("info", "Not enough frames sampled.")])
    t = np.array([s[0] for s in smp])
    sg = np.array([max(_sigma(im), 0.05) for _, im in smp])
    ls = np.log2(sg)
    f, ev_, score = [], [], 0
    f.append(finding("info", f"Grain level across the clip: {sg.min():.2f} to {sg.max():.2f} (median {np.median(sg):.2f})."))
    steps = step_changes(ls, 3, 0.8)
    cutt = [ctx["ft"][c] for c in ctx["cuts"]]
    for i, d in steps[:3]:
        near = any(abs(t[i] - c) < ctx["dur"] / len(smp) * 1.6 for c in cutt)
        score = max(score, 52 if near else 62)
        f.append(finding("warn", f"Grain {'rises' if d > 0 else 'falls'} by about {2 ** abs(d):.1f}x around {fmt_t(t[i])}{' (at a cut)' if near else ' without any cut'}."))
        ev_.append(ev(t[i] - ctx["dur"] / len(smp) / 2, f"Sensor-noise level changes {2 ** abs(d):.1f}x here: possibly a different source", "warn"))
    # compare right before and right after each hard cut
    pairs = []
    for c in ctx["cuts"][:6]:
        tc = float(ctx["ft"][c])
        pairs.append((tc, max(0, tc - 0.35), tc + 0.2))
    if pairs:
        pngs = ff.frames_at(ctx["path"], [x for p in pairs for x in (p[1], p[2])])
        for k, (tc, _, _) in enumerate(pairs):
            a, b = pngs[2 * k], pngs[2 * k + 1]
            if a and b:
                sa, sb = max(_sigma(Image.open(io.BytesIO(a)).convert("RGB")), 0.05), max(_sigma(Image.open(io.BytesIO(b)).convert("RGB")), 0.05)
                ratio = max(sa, sb) / min(sa, sb)
                if ratio >= 2.3 and max(sa, sb) > 0.5:
                    score = max(score, 58)
                    f.append(finding("warn", f"At the cut at {fmt_t(tc)} the grain changes {min(ratio, 10):.1f}x{'+' if ratio > 10 else ''} ({sa:.2f} then {sb:.2f}): the two shots probably come from different sources."))
                    ev_.append(ev(tc, f"Grain level differs {min(ratio, 10):.1f}x{'+' if ratio > 10 else ''} across this cut: different camera or source", "warn"))
    if score == 0:
        f.append(finding("good", "Grain is consistent over time and across cuts."))
    tv, vv = downsample_max(sg, t, 200)
    return result(score, 0.5, f, ev_, {"noise_min": round(float(sg.min()), 3), "noise_max": round(float(sg.max()), 3)}, series={"id": "noise", "label": "Sensor-noise level", "t": tv, "v": vv})


# ---------------------------------------------------------------- 8. frame-level image forensics
@engine(REG, "v_frames", "Frame-Level Image Forensics", 1.0,
        does="It pulls full-colour frames out of the video and runs the image tests (error-level, noise map and clone detection) on them to find locally edited or pasted areas.",
        good="The sampled frames show no locally edited areas.",
        info="A few frames show odd areas, which video compression often causes.",
        bad="Several frames show areas that react differently to the tests, as if something was pasted, cloned or retouched inside the picture.",
        limit="Video compression is very aggressive and creates false alarms. Treat bright areas as leads only.")
def vframes(ctx):
    smp = ctx["samples"]
    if not smp:
        return result(0, 0.1, [finding("info", "No frames could be sampled.")])
    from ..engines import fuse
    pick = [smp[int(i)] for i in np.linspace(0, len(smp) - 1, min(6, len(smp)))]
    rows = []
    for t, im in pick:
        c = {"img": im, "pil": im, "bytes": b"", "format": "FRAME", "ext": "png"}
        rs = []
        for e in (ela, noise_eng, copymove):
            try:
                r = e.analyze(c)
            except Exception:
                continue
            r.update(id=e.ID, name=e.NAME, weight=e.WEIGHT)
            rs.append(r)
        fused = fuse(rs)
        rows.append((t, im, rs, fused["score"]))
    scores = np.array([r[3] for r in rows])
    f, ev_ = [], []
    med = float(np.median(scores))
    # Compression makes EVERY frame of a video look a little odd, so only frames that stand out from their siblings count.
    hot = [r for r in rows if r[3] >= 55 and r[3] - med >= 25]
    score = min(80.0, 1.4 * max(0.0, float(np.percentile(scores, 85)) - med) + 0.15 * med) * (1.0 if len(hot) >= 2 else 0.8)
    f.append(finding("info", f"Tested {len(rows)} frames. Frame scores: {', '.join(f'{s:.0f}' for s in scores)} (typical {med:.0f})."))
    for t, _, _, s in hot[:4]:
        ev_.append(ev(t, f"This frame stands out from the others (score {s:.0f} vs typical {med:.0f})", "info", kind="note"))
    if len(hot) >= 2:
        f.append(finding("warn", f"{len(hot)} of {len(rows)} frames show areas that look pasted, cloned or retouched compared with the rest of the video."))
    elif hot:
        f.append(finding("info", "One frame stands out. A single frame is not enough to call it, since compression often causes it."))
    else:
        f.append(finding("good", "No frame stands out from the others."))
    if med >= 60:
        f.append(finding("info", "All frames score high in the same way. That is usually flat graphics or heavy compression, not editing."))
    worst = max(rows, key=lambda r: r[3])
    best_eng = max(worst[2], key=lambda r: r["score"] * r["confidence"])
    vis = {}
    hm = best_eng.get("heatmap")
    if hm is not None and best_eng.get("heatmap_kind") != "spectrum":
        vis["v_frames"] = to_png(Image.blend(worst[1], heat_image(hm, worst[1].size).convert("RGB"), 0.55))
    else:
        vis["v_frames"] = to_png(worst[1])
    return result(score, 0.4, f, ev_, {"frames_tested": len(rows), "worst_frame_score": round(float(scores.max()), 1), "worst_frame_at": round(worst[0], 2)},
                  _visuals=vis, _visual_labels={"v_frames": f"Most suspicious frame ({fmt_t(worst[0])}) · {best_eng['name']}"})


# ---------------------------------------------------------------- 9. synthetic / generated video
@engine(REG, "v_synth", "AI-Generated Video Clues", 1.1,
        does="It looks for content-credential marks (C2PA) and AI-tool names stored in the file, and runs the synthetic-image heuristics on sample frames.",
        good="No AI-generation marks and the frames look like camera footage statistically.",
        info="Some frames look unusually clean or smooth. That also happens with denoised or heavily filtered camera video.",
        bad="The file declares that it was made by an AI tool, or carries content credentials that say so.",
        limit="Without a marker, this is only a weak statistical hint. Modern generators can be nearly impossible to tell apart, and marks are removed by re-uploading.", recode=True)
def vsynth(ctx):
    marks = ctx.get("ai_markers", [])
    smp = ctx["samples"]
    f, ev_ = [], []
    sc = []
    for _, im in smp[:: max(1, len(smp) // 4)][:4]:
        try:
            sc.append(synthetic.analyze({"img": im, "pil": im, "bytes": b"", "format": "FRAME", "ext": "png"})["score"])
        except Exception:
            pass
    hint = float(np.mean(sc)) if sc else 0.0
    if marks:
        f.append(finding("alert", f"AI / content-credential markers found in the file: {', '.join(marks)}."))
        return result(92, 0.9, f, [ev(0, "File declares AI generation or content credentials", "alert", kind="note")], {"markers": len(marks), "frame_hint": round(hint, 1)})
    if hint >= 40:
        f.append(finding("info", f"Sample frames look unusually clean/smooth (hint score {hint:.0f}). Weak clue only."))
    else:
        f.append(finding("good", "No AI-generation markers and frames look statistically like camera footage."))
    f.append(finding("info", "Heuristic mode: this cannot prove that a video is real or generated."))
    return result(hint * 0.8, 0.3, f, [], {"markers": 0, "frame_hint": round(hint, 1)})


VIDEO_ENGINES = REG
