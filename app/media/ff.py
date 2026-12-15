"""Thin, safe wrappers around ffprobe / ffmpeg. Everything returns plain Python / numpy data."""
import json
import os
import re
import shutil
import struct
import subprocess

import numpy as np

MAX_VIDEO_S = float(os.environ.get("MAX_VIDEO_SECONDS", 300))   # only the first N seconds of a video are analysed
MAX_AUDIO_S = float(os.environ.get("MAX_AUDIO_SECONDS", 300))
AUDIO_SR = 44100
TINY_W, TINY_H = 96, 54


def _find(name):
    p = shutil.which(name)
    if p:
        return p
    try:  # optional helper package that downloads static binaries on first use
        import static_ffmpeg
        static_ffmpeg.add_paths()
        return shutil.which(name)
    except Exception:
        return None


FFMPEG, FFPROBE = _find("ffmpeg"), _find("ffprobe")


def available():
    return bool(FFMPEG and FFPROBE)


def _run(cmd, timeout=240):
    return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)


def probe(path):
    p = _run([FFPROBE, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path], 60)
    if p.returncode != 0:
        raise ValueError("Not a readable media file: " + p.stderr.decode("utf-8", "replace")[:200])
    return json.loads(p.stdout or b"{}")


def fnum(v, default=None):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def video_stream(pr):
    return next((s for s in pr.get("streams", []) if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")), None)


def audio_stream(pr):
    return next((s for s in pr.get("streams", []) if s.get("codec_type") == "audio"), None)


def duration(pr):
    d = fnum(pr.get("format", {}).get("duration"))
    if d:
        return d
    return max([fnum(s.get("duration"), 0) for s in pr.get("streams", [])] or [0])


def frame_table(path, limit_s):
    """Per-frame facts from the container: time, size, type, key flag, byte position, dimensions."""
    p = _run([FFPROBE, "-v", "error", "-select_streams", "v:0", "-read_intervals", f"%+{int(limit_s)}", "-print_format", "json",
              "-show_entries", "frame=best_effort_timestamp_time,pts_time,pkt_dts_time,pkt_size,pkt_pos,pict_type,key_frame,width,height",
              path], 300)
    rows = []
    for f in json.loads(p.stdout or b"{}").get("frames", []):
        t = fnum(f.get("best_effort_timestamp_time"))
        if t is None:
            t = fnum(f.get("pts_time"))
        if t is None:
            t = fnum(f.get("pkt_dts_time"))
        rows.append({"t": t, "size": int(fnum(f.get("pkt_size"), 0) or 0), "pos": int(fnum(f.get("pkt_pos"), -1) or -1),
                     "type": f.get("pict_type", "?"), "key": f.get("key_frame") in (1, "1"), "w": f.get("width"), "h": f.get("height")})
    return rows


def decode_tiny(path, limit_s):
    """Every frame, shrunk to 96x54 grayscale -> array (N, 54, 96) uint8."""
    cmd = [FFMPEG, "-v", "error", "-t", str(limit_s), "-i", path, "-an", "-sn", "-vf",
           f"scale={TINY_W}:{TINY_H}:flags=area,format=gray", "-fps_mode", "passthrough", "-f", "rawvideo", "-"]
    p = _run(cmd, 600)
    if p.returncode != 0 and not p.stdout:  # older ffmpeg without -fps_mode
        cmd[cmd.index("-fps_mode")] = "-vsync"
        cmd[cmd.index("passthrough")] = "0"
        p = _run(cmd, 600)
    n = len(p.stdout) // (TINY_W * TINY_H)
    return np.frombuffer(p.stdout, dtype=np.uint8)[: n * TINY_W * TINY_H].reshape(n, TINY_H, TINY_W)


def _split_pngs(data):
    out, i, sig = [], 0, b"\x89PNG\r\n\x1a\n"
    while True:
        i = data.find(sig, i)
        if i < 0:
            return out
        j = i + 8
        while j + 8 <= len(data):
            ln = struct.unpack(">I", data[j:j + 4])[0]
            typ = data[j + 4:j + 8]
            j += 12 + ln
            if typ == b"IEND":
                break
        out.append(data[i:j])
        i = j


def frames_at(path, times, width=640):
    """Decode one colour frame at each time (seconds). Returns a list of PNG bytes (None when a seek failed)."""
    out = []
    for t in times:
        p = _run([FFMPEG, "-v", "error", "-ss", f"{max(0, t):.3f}", "-i", path, "-frames:v", "1", "-an", "-vf", f"scale='min({width},iw)':-2",
                  "-f", "image2pipe", "-c:v", "png", "-"], 60)
        out.append(p.stdout if p.stdout[:4] == b"\x89PNG" else None)
    return out


def sample_frames(path, dur, n, width=640):
    """About n colour frames spread evenly over the clip -> list of (time, png bytes)."""
    n = max(1, int(n))
    step = dur / n
    p = _run([FFMPEG, "-v", "error", "-t", str(dur), "-i", path, "-an", "-sn", "-vf", f"fps=1/{step:.4f},scale='min({width},iw)':-2",
              "-f", "image2pipe", "-c:v", "png", "-"], 600)
    pngs = _split_pngs(p.stdout)
    return [((i + 0.5) * step, b) for i, b in enumerate(pngs[:n])]


def decode_audio(path, limit_s, sr=AUDIO_SR):
    p = _run([FFMPEG, "-v", "error", "-t", str(limit_s), "-i", path, "-vn", "-sn", "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"], 600)
    return np.frombuffer(p.stdout[: len(p.stdout) // 4 * 4], dtype=np.float32).copy()


def decode_errors(path, limit_s=600):
    """Number of decoder complaints (damaged / spliced packets) while reading the whole file."""
    p = _run([FFMPEG, "-v", "warning", "-t", str(limit_s), "-i", path, "-f", "null", "-"], 600)
    bad = re.compile(r"error|invalid|corrupt|missing|truncat|illegal|overread|damaged|incomplete|concealment|header", re.I)
    lines = [l for l in p.stderr.decode("utf-8", "replace").splitlines() if l.strip() and bad.search(l) and "Guessed Channel Layout" not in l]
    return len(lines), lines[:5]
