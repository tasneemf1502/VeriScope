"""Generate small demo videos and audio files into samples/ (needs ffmpeg). Run: python scripts/make_media_samples.py

  clean_video.mp4        one encode, one source              -> should look authentic
  spliced_reencoded.mp4  two different sources, cut at 5.0 s  -> cut + grain change + audio change
  spliced_streamcopy.mp4 two separately encoded clips joined without re-encoding -> encoder/GOP/edit traces
  frozen_patch.mp4       footage frozen for 1.6 s and a jump  -> freeze + timing
  clean_audio.wav        steady room tone                     -> should look authentic
  spliced_audio.wav      room-tone change, pasted copy, inserted silence, hard joins
"""
import os
import subprocess
import sys
import wave

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "samples")
os.makedirs(OUT, exist_ok=True)
FF = ["ffmpeg", "-v", "error", "-y"]
SR = 44100


def run(*a):
    subprocess.run(FF + list(a), check=True)


def speech(seconds, seed, room_db=-58, f0_base=130):
    """Speech-like signal: voiced bursts with harmonics, separated by pauses of room tone."""
    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    x = np.zeros(n)
    t = 0.3
    while t < seconds - 0.7:
        d = rng.uniform(0.25, 0.7)
        i0, i1 = int(t * SR), int((t + d) * SR)
        tt = np.arange(i1 - i0) / SR
        f0 = f0_base * (1 + 0.25 * np.sin(2 * np.pi * rng.uniform(1, 3) * tt) + rng.uniform(0, 0.4))
        ph = 2 * np.pi * np.cumsum(f0) / SR
        sig = sum(np.sin(k * ph) / k ** 1.1 for k in range(1, 28))
        sig *= np.hanning(len(tt)) * rng.uniform(0.18, 0.32)
        x[i0:i1] += sig
        t += d + rng.uniform(0.15, 0.55)
    noise = rng.normal(0, 1, n)
    x += noise * 10 ** (room_db / 20)
    return x


def write_wav(path, x):
    x = np.clip(x, -1, 1)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((x * 32767).astype("<i2").tobytes())


def audio_samples():
    clean = speech(30, 1)
    write_wav(os.path.join(OUT, "clean_audio.wav"), clean)
    a = speech(30, 1)
    b = speech(30, 7, room_db=-40, f0_base=150)   # another room: 18 dB noisier
    out = a.copy()
    out[int(12 * SR):int(20 * SR)] = b[int(12 * SR):int(20 * SR)]       # pasted from another recording (hard joins)
    out[int(24 * SR):int(25.5 * SR)] = out[int(5 * SR):int(6.5 * SR)]   # exact copy of 1.5 s from earlier
    out[int(8.5 * SR):int(8.58 * SR)] = 0.0                              # inserted digital silence
    write_wav(os.path.join(OUT, "spliced_audio.wav"), out)


ASSETS = os.path.join(HERE, "assets")


def photo(name, w=960, h=640):
    """Slow camera pan over a real photograph, so the frames look like natural footage."""
    return ["-loop", "1", "-framerate", "25", "-i", os.path.join(ASSETS, name)]


def pan(noise):
    return (f"scale=960:640,crop=480:270:x='240+200*sin(0.5*t)':y='185+40*sin(0.9*t)',noise=alls={noise}:allf=t+u,format=yuv420p")


def video_samples():
    V1, V2 = (photo("coffee.png"), pan(6)), (photo("chelsea.png"), pan(22))
    a1 = "anoisesrc=color=pink:amplitude=0.05:sample_rate=44100"
    a2 = "sine=frequency=330:sample_rate=44100"
    tmp = os.path.join(OUT, "_tmp")
    os.makedirs(tmp, exist_ok=True)
    enc = lambda g, b: ["-c:v", "libx264", "-preset", "veryfast", "-g", str(g), "-bf", str(b), "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k"]
    # clean: one source, one encode, 12 s
    run(*V1[0], "-f", "lavfi", "-i", a1, "-vf", V1[1], "-t", "12", *enc(50, 2), "-movflags", "+faststart", os.path.join(OUT, "clean_video.mp4"))
    # clip files for splicing
    run(*V1[0], "-f", "lavfi", "-i", a1, "-vf", V1[1], "-t", "6", *enc(50, 2), os.path.join(tmp, "a.mp4"))
    run(*V2[0], "-f", "lavfi", "-i", a2, "-vf", V2[1], "-af", "volume=0.15", "-t", "6", *enc(30, 0), os.path.join(tmp, "b.mp4"))
    lst = os.path.join(tmp, "list.txt")
    with open(lst, "w") as f:
        f.write("file 'a.mp4'\nfile 'b.mp4'\n")
    # stream copy join (no re-encode)
    run("-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", os.path.join(OUT, "spliced_streamcopy.mp4"))
    # re-encoded join (hard cut survives, encoder traces are cleaned)
    run("-f", "concat", "-safe", "0", "-i", lst, *enc(50, 2), os.path.join(OUT, "spliced_reencoded.mp4"))
    # freeze + jump: frame 3.0 s is held for 1.6 s, then the clip continues 1.6 s later
    run(*V1[0], "-f", "lavfi", "-i", a1, "-t", "12",
        "-filter_complex", f"[0:v]{V1[1]},split=3[s1][s2][s3];[s1]trim=0:3,setpts=PTS-STARTPTS[a];[s2]trim=3:3.04,setpts=PTS-STARTPTS,loop=39:1:0[f];[s3]trim=4.6:12,setpts=PTS-STARTPTS[c];[a][f][c]concat=n=3:v=1:a=0[v]",
        "-map", "[v]", "-map", "1:a", "-shortest", *enc(50, 2), os.path.join(OUT, "frozen_patch.mp4"))
    for fn in os.listdir(tmp):
        os.remove(os.path.join(tmp, fn))
    os.rmdir(tmp)


if __name__ == "__main__":
    audio_samples()
    try:
        video_samples()
    except (OSError, subprocess.CalledProcessError) as e:
        sys.exit(f"Video samples need ffmpeg: {e}")
    print("Samples written to", os.path.abspath(OUT))
