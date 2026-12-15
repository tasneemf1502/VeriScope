"""Audio forensics: 8 checks for splices, pasted segments, mismatched recordings and generator markers.

They run on audio files and also on the soundtrack of a video (same checks, same timeline events)."""
import os
import re

import numpy as np

from . import ff
from .base import band, downsample_max, engine, ev, finding, fmt_t, result, step_changes
from ..utils import colormap

REG = []
SR = ff.AUDIO_SR

EDITORS = ["audacity", "adobe audition", "garageband", "logic pro", "fl studio", "ableton", "reaper", "wavepad", "ocenaudio", "pro tools",
           "cubase", "studio one", "sound forge", "goldwave", "nuendo", "bandlab", "soundtrap", "capcut", "descript", "adobe premiere"]
AI_VOICE = ["elevenlabs", "eleven labs", "resemble", "murf", "play.ht", "playht", "wellsaid", "overdub", "lovo", "speechify", "amazon polly",
            "text-to-speech", "tts", "coqui", "xtts", "vall-e", "suno", "udio", "musicgen", "stable audio", "ai generated", "ai-generated"]
PROV_RE = re.compile(rb"jumb.{0,64}c2pa|contentcredentials|trainedalgorithmicmedia", re.S | re.I)


# ---------------------------------------------------------------- helpers
def stft_mag(x, n=2048, hop=1024):
    if len(x) < n:
        x = np.pad(x, (0, n - len(x)))
    w = np.hanning(n).astype(np.float32)
    view = np.lib.stride_tricks.sliding_window_view(x, n)[::hop]
    out = np.empty((len(view), n // 2 + 1), dtype=np.float32)
    for a in range(0, len(view), 512):
        out[a:a + 512] = np.abs(np.fft.rfft(view[a:a + 512] * w, axis=1))
    return out


def frame_db(x, sr, ms=20):
    blk = int(sr * ms / 1000)
    n = len(x) // blk
    fr = x[: n * blk].reshape(n, blk)
    return 20 * np.log10(np.sqrt((fr.astype(np.float64) ** 2).mean(axis=1)) + 1e-9), blk / sr


def _tags_text(pr):
    parts = []
    for blob in [pr.get("format", {})] + pr.get("streams", []):
        for k, v in (blob.get("tags") or {}).items():
            parts.append(f"{k}={v}")
    return " ".join(parts).lower()


def _runs(mask):
    d = np.diff(np.concatenate([[0], mask.astype(np.int8), [0]]))
    return list(zip(np.where(d == 1)[0], np.where(d == -1)[0]))


def prepare(path, filename, pr, platform=None, limit=None):
    x = ff.decode_audio(path, limit or ff.MAX_AUDIO_S)
    full = ff.duration(pr)
    ctx = {"path": path, "filename": filename, "ext": filename.rsplit(".", 1)[-1].lower() if "." in filename else "", "probe": pr, "x": x, "sr": SR,
           "dur": len(x) / SR, "full_dur": full, "truncated": bool(full and full > len(x) / SR + 1), "platform": platform, "size": os.path.getsize(path)}
    return ctx


# ---------------------------------------------------------------- 1. metadata
@engine(REG, "metadata", "Audio Metadata Forensics", 1.0,
        does="It reads the hidden information in the audio file: title, encoder, recording date, and the names of editing programs or AI voice tools.",
        good="The tags look like a normal recording or download.",
        info="Few or generic tags. Many apps and platforms strip them.",
        bad="The file names an audio editor or an AI voice tool, so it was probably edited or generated.",
        limit="Tags are trivial to edit or delete. They are a claim, not proof.", recode=True)
def ameta(ctx):
    pr, f, table = ctx["probe"], [], {}
    fmt, st = pr.get("format", {}), ff.audio_stream(pr) or {}
    table["Container"] = f"{fmt.get('format_name', '?')} · {ff.fnum(fmt.get('size'), 0) / 1e6:.2f} MB · {ff.duration(pr):.2f} s"
    table["Audio"] = f"{st.get('codec_name')} · {st.get('sample_rate')} Hz · {st.get('channels')} ch · {ff.fnum(st.get('bit_rate') or fmt.get('bit_rate'), 0) / 1000:.0f} kbps"
    for k, v in {**(fmt.get("tags") or {}), **(st.get("tags") or {})}.items():
        table[k] = str(v)[:160]
    text = _tags_text(pr)
    ed = sorted({e for e in EDITORS if e in text})
    ai = sorted({t for t in AI_VOICE if re.search(r"(?<![a-z])" + re.escape(t) + r"(?![a-z])", text)})
    try:
        with open(ctx["path"], "rb") as fh:
            head = fh.read(4 * 1024 * 1024)
        if PROV_RE.search(head):
            ai.append("C2PA / content credentials")
    except OSError:
        pass
    ctx["ai_markers"] = ai
    score = 8
    if ai:
        score = 90
        f.append(finding("alert", f"AI voice / generation markers found: {', '.join(ai)}."))
    if ed:
        score = max(score, 52)
        f.append(finding("warn", f"Audio editor named in the file: {', '.join(ed)}."))
    enc = next((v for k, v in table.items() if k.lower() == "encoder"), "")
    if enc:
        f.append(finding("info", f"Encoder tag: {enc}."))
    if len(table) <= 2:
        score = max(score, 12 if ctx["ext"] in ("wav", "flac", "aiff", "aif") else 20)
        f.append(finding("info", "No tags at all (no title, date or encoder). Recorders and downloads often carry some; editors and converters often strip them."))
    if not f:
        f.append(finding("good", "Tags are present and unremarkable."))
    if ctx["platform"]:
        f.append(finding("info", f"This copy came from {ctx['platform']}, which rewrites tags, so this check is weak."))
    return result(score, 0.6, f, metrics={"fields": len(table), "ai_markers": len(ai), "editor_markers": len(ed)}, table=table)


# ---------------------------------------------------------------- 2. structure
FAMILY = {"mp3": {"mp3"}, "wav": {"wav"}, "flac": {"flac"}, "aac": {"aac"}, "ogg": {"ogg", "oga", "opus"}, "aiff": {"aiff", "aif"}, "asf": {"wma", "wmv", "asf"},
          "amr": {"amr"}, "mov,mp4,m4a,3gp,3g2,mj2": {"m4a", "mp4", "mov", "3gp", "m4b"}, "matroska,webm": {"webm", "mka", "mkv"}}


@engine(REG, "filecheck", "Audio File Structure", 1.1,
        does="It checks that the file really is what its name says, whether bytes are left over after the audio, whether several files were glued together, and whether the decoder complains.",
        good="The file is built like one clean recording.",
        info="The file is slightly unusual, for example an odd header, which some recorders produce.",
        bad="The file has decoder errors, glued-together headers or extra bytes. That points to cutting, joining or damage.",
        limit="Re-saving the file as a whole cleans most of these traces.", recode=True)
def astruct(ctx):
    pr, f, score = ctx["probe"], [], 0
    fmt = pr.get("format", {})
    name, ext, size = fmt.get("format_name", "?"), ctx["ext"], ctx["size"]
    metrics = {"real_format": name, "trailing_bytes": 0, "jpeg_quality": None}
    ok = FAMILY.get(name)
    if ok is not None and ext and ext not in ok:
        score = 45
        f.append(finding("alert", f"File is named .{ext} but its content is {name}. It was renamed or converted."))
    with open(ctx["path"], "rb") as fh:
        raw = fh.read(min(size, 64 * 1024 * 1024))
    if name == "wav" and raw[:4] == b"RIFF":
        declared = int.from_bytes(raw[4:8], "little") + 8
        if declared not in (size, 0xFFFFFFFF + 8) and declared < size - 64:
            score = max(score, 50)
            metrics["trailing_bytes"] = size - declared
            f.append(finding("warn", f"The WAV header says {declared} bytes but the file has {size}. {size - declared} extra bytes follow the audio."))
    if name == "mp3":
        ids = len(re.findall(rb"ID3[\x02-\x04]\x00", raw[10:]))
        xing = raw.count(b"Xing") + raw.count(b"Info")
        if ids >= 1 or xing > 1:
            score = max(score, 52)
            f.append(finding("alert", f"{ids + 1} ID3 tag blocks / {xing} length headers found. Several MP3 files were glued together."))
    n_err, lines = ff.decode_errors(ctx["path"])
    if n_err:
        score = max(score, min(70, 35 + 6 * n_err))
        f.append(finding("warn", f"The decoder reported {n_err} problem(s) while reading, e.g. \"{lines[0][:90]}\". Cutting or joining at the wrong place causes this."))
    sd, fd = ff.fnum((ff.audio_stream(pr) or {}).get("duration")), ff.fnum(fmt.get("duration"))
    if sd and fd and abs(sd - fd) > 0.6:
        score = max(score, 25)
        f.append(finding("warn", f"Stream length ({sd:.2f} s) differs from container length ({fd:.2f} s)."))
    if not f:
        f.append(finding("good", "File structure looks like one clean recording."))
    metrics["decoder_errors"] = n_err
    return result(score, 0.75, f, metrics=metrics)


# ---------------------------------------------------------------- 3. splice / discontinuity
@engine(REG, "a_splice", "Splice & Discontinuity Detection", 1.3,
        does="It scans the waveform for sudden jumps (clicks where two recordings were joined) and for stretches of perfect digital silence in the middle of speech.",
        good="The waveform is smooth with no joins or inserted silence.",
        info="A few clicks were found. Real-world sounds like door slams or mouth noises cause this too.",
        bad="Sharp jumps or perfect silence sit in the middle of the audio, which is what a cut-and-paste looks like.",
        limit="Fast edits with crossfades leave no click. Natural sharp sounds look similar to splices.")
def asplice(ctx):
    x, sr = ctx["x"], ctx["sr"]
    if len(x) < sr * 2:
        return result(0, 0.1, [finding("info", "Audio too short.")])
    f, ev_, score = [], [], 0
    d = np.abs(np.diff(x)).astype(np.float64)
    blk = int(sr * 0.02)
    nb = len(d) // blk
    D = d[: nb * blk].reshape(nb, blk)
    peak, rms = D.max(axis=1), np.sqrt((D ** 2).mean(axis=1)) + 1e-9
    pad = np.pad(rms, 8, mode="edge")
    local = np.median(np.lib.stride_tricks.sliding_window_view(pad, 17), axis=1)
    ratio = peak / np.maximum(local, 1e-4)
    clicks = [int(i) for i in np.where((ratio > 32) & (peak > 0.05))[0]]
    merged = []
    for i in clicks:
        if not merged or i - merged[-1] > 5:
            merged.append(i)
    for i in merged[:12]:
        t = i * blk / sr
        ev_.append(ev(t, f"Sudden jump in the waveform (x{ratio[i]:.0f} normal): possible splice point", "warn"))
    if merged:
        score = 24 + min(46, 11 * len(merged))
        f.append(finding("warn" if len(merged) > 1 else "info", f"{len(merged)} sudden waveform jump(s), first at {fmt_t(merged[0] * blk / sr)}."))
    zero = np.abs(x) < 1e-6
    gaps = []
    for a, b in _runs(zero):
        if b - a >= sr * 0.03 and a > sr * 0.5 and b < len(x) - sr * 0.5:
            pre = np.sqrt(np.mean(x[max(0, a - int(sr * .1)):a].astype(np.float64) ** 2) + 1e-12)
            post = np.sqrt(np.mean(x[b:b + int(sr * .1)].astype(np.float64) ** 2) + 1e-12)
            if min(pre, post) > 10 ** (-52 / 20):
                gaps.append((a / sr, (b - a) / sr))
    for t, ln in gaps[:8]:
        ev_.append(ev(t, f"{ln * 1000:.0f} ms of perfect digital silence inside active audio", "warn", end=t + ln))
    if gaps:
        score = max(score, 40 + min(30, 10 * len(gaps)))
        f.append(finding("warn", f"{len(gaps)} stretch(es) of perfect digital silence between loud parts (first at {fmt_t(gaps[0][0])}). Real rooms are never perfectly silent; this is an inserted or cut gap."))
    if not merged and not gaps:
        f.append(finding("good", "No sudden jumps and no inserted digital silence."))
    return result(score, 0.55, f, ev_, {"jumps": len(merged), "silence_gaps": len(gaps)})


# ---------------------------------------------------------------- 4. noise floor
@engine(REG, "a_noise", "Background-Noise Consistency", 1.2,
        does="It measures the quiet background (room tone, hiss) second by second and looks for places where it suddenly changes while the voice level stays the same.",
        good="The background noise is steady, so it sounds like one room and one recording.",
        info="The background changes a bit, which normal movement or music can cause.",
        bad="The background noise jumps at certain moments, which points to pieces recorded in different places or devices being joined.",
        limit="Noise gates, music beds and changing environments move the noise floor without any editing.")
def anoise(ctx):
    db, step = frame_db(ctx["x"], ctx["sr"])
    per = int(round(1.0 / step))
    nw = len(db) // per
    if nw < 9:
        return result(0, 0.1, [finding("info", "Audio shorter than ten seconds. This check needs a longer recording.")])
    W = db[: nw * per].reshape(nw, per)
    floor = np.maximum(np.percentile(W, 10, axis=1), -90)
    sig = np.percentile(W, 90, axis=1)
    f, ev_, score = [], [], 0
    f.append(finding("info", f"Background level ranges from {floor.min():.0f} to {floor.max():.0f} dBFS (median {np.median(floor):.0f})."))
    real = []
    for i, d in step_changes(floor, 3, 6.0)[:6]:
        ds = np.median(sig[i:i + 3]) - np.median(sig[max(0, i - 3):i])
        if abs(d) > 1.5 * abs(ds) and max(floor[i - 3:i + 3]) > -80:
            real.append((i, d))
    used = set()
    for a_, (i, d) in enumerate(real):          # an opposite step soon after = a pasted section from another room
        for j, d2 in real[a_ + 1:]:
            if d * d2 < 0 and j - i <= 60 and i not in used:
                used.update((i, j))
                score = max(score, 85)
                f.append(finding("alert", f"From {fmt_t(i)} to {fmt_t(j)} the background noise is {abs(d):.0f} dB {'higher' if d > 0 else 'lower'} than the rest, then returns: a section recorded elsewhere was pasted in."))
                ev_.append(ev(i, f"A section with different background noise starts here ({abs(d):.0f} dB {'louder' if d > 0 else 'quieter'})", "alert", end=j))
                ev_.append(ev(j, "The original background noise returns here: end of the pasted section", "alert"))
    for i, d in real:
        if i in used:
            continue
        score = max(score, 45 + min(30, abs(d) * 2.2))
        f.append(finding("warn", f"Background noise {'rises' if d > 0 else 'drops'} by {abs(d):.0f} dB around {fmt_t(i)} while the main level stays about the same."))
        ev_.append(ev(i, f"Background noise changes {abs(d):.0f} dB here: room tone mismatch", "warn"))
    if score == 0:
        f.append(finding("good", "Background noise is consistent through the whole recording."))
    t, v = downsample_max(floor, np.arange(nw) + 0.5, 300)
    return result(score, 0.5, f, ev_, {"floor_min_db": round(float(floor.min()), 1), "floor_max_db": round(float(floor.max()), 1)},
                  series={"id": "floor", "label": "Background-noise level (dB)", "t": t, "v": [round(a + 90, 2) for a in v]})


# ---------------------------------------------------------------- 5. bandwidth
def _cutoff(p_db, freqs):
    k = np.ones(7) / 7
    sm = np.convolve(p_db, k, mode="same")
    ref = np.median(sm[(freqs >= 1000) & (freqs <= 6000)])
    thr = ref - 32
    start = int(np.searchsorted(freqs, 6000))
    for i in range(start, len(sm)):
        if sm[i] < thr and (sm[i:] < thr + 8).all():
            return float(freqs[i]), float(ref)
    return None, float(ref)


@engine(REG, "a_band", "Bandwidth & Compression History", 1.0,
        does="It finds the highest frequency present (the cut-off left by MP3/AAC compression) in each part of the file and checks that every part was compressed the same way.",
        good="The frequency range is the same everywhere.",
        info="The file shows a cut-off typical of lossy compression. That is normal for downloads.",
        bad="Different parts of the file have different frequency cut-offs, or a lossless file was clearly made from a lossy one. Parts come from different sources.",
        limit="Quiet or very dull passages have little high-frequency content, so the cut-off is hard to measure there.")
def aband(ctx):
    x, sr = ctx["x"], ctx["sr"]
    if len(x) < sr * 6:
        return result(0, 0.1, [finding("info", "Audio too short.")])
    S = stft_mag(x)
    freqs = np.fft.rfftfreq(2048, 1 / sr)
    fr_per = int(4 * sr / 1024)
    ns = len(S) // fr_per
    cuts, ref_ok = [], []
    for s in range(ns):
        P = 20 * np.log10(S[s * fr_per:(s + 1) * fr_per].mean(axis=0) + 1e-9)
        c, ref = _cutoff(P, freqs)
        if ref > -20 - 60:  # segment has enough signal
            cuts.append(c if c else sr / 2)
            ref_ok.append(s)
    f, ev_, score = [], [], 0
    if len(cuts) < 3:
        return result(0, 0.2, [finding("info", "Not enough usable signal to measure the frequency cut-off.")])
    med = float(np.median(cuts))
    ext = ctx["ext"]
    f.append(finding("info", f"Typical frequency ceiling: {med / 1000:.1f} kHz (full range is {sr / 2000:.1f} kHz)."))
    lossless = ext in ("wav", "flac", "aiff", "aif")
    if med < 0.9 * sr / 2 and lossless:
        score = 30
        f.append(finding("warn", f"This is a lossless file, but nothing is above {med / 1000:.1f} kHz. The sound was compressed (MP3/AAC) before and then saved lossless."))
    off = [i for i, c in zip(ref_ok, cuts) if abs(c - med) > 1800]
    runs = _runs(np.isin(np.arange(ns), off))
    for a, b in runs:
        if b - a >= 1:
            score = max(score, 55)
            ev_.append(ev(a * 4, f"Frequency ceiling here differs from the rest ({np.median([cuts[ref_ok.index(i)] for i in range(a, b) if i in ref_ok]) / 1000:.1f} kHz vs {med / 1000:.1f} kHz)", "warn", end=b * 4))
            f.append(finding("warn", f"From {fmt_t(a * 4)} to {fmt_t(b * 4)} the frequency ceiling differs from the rest: this part was compressed differently, so it likely comes from another source."))
    if not runs and score == 0:
        f.append(finding("good", "Every part of the file has the same frequency ceiling."))
    return result(score, 0.55, f, ev_, {"ceiling_khz": round(med / 1000, 2), "segments": ns})


# ---------------------------------------------------------------- 6. cloned segments
def _bands(S, n=20):
    edges = np.unique(np.geomspace(2, S.shape[1] - 1, n + 1).astype(int))
    return np.stack([np.log10(S[:, a:b].mean(axis=1) + 1e-6) for a, b in zip(edges[:-1], edges[1:])], axis=1)


@engine(REG, "a_clone", "Copy-Paste (Cloned Segment) Detection", 1.2,
        does="It slices the audio into one-second pieces and looks for pieces that are practically identical to another piece elsewhere, such as a cough, a word or room tone pasted twice.",
        good="No piece of audio repeats another one.",
        info="Some repeating patterns exist. Music with loops does this by design.",
        bad="At least one piece is an almost exact copy of another piece, which natural sound never does.",
        limit="Electronic music, ringtones, sirens and beeps repeat on purpose. Short ones may be missed.")
def aclone(ctx):
    x = ctx["x"]
    if len(x) < ctx["sr"] * 8:
        return result(0, 0.1, [finding("info", "Audio too short.")])
    y = x[::4]
    sr = ctx["sr"] // 4
    n, hop = 1024, 512
    S = stft_mag(y, n, hop)
    B = _bands(S)
    Wn, step = 24, 2
    starts = np.arange(0, len(B) - Wn, step)
    V = np.stack([B[s:s + Wn].ravel() for s in starts])
    frame_lvl = B.mean(axis=1)
    floor = np.percentile(frame_lvl, 5)
    level = np.array([frame_lvl[s:s + Wn].max() - floor for s in starts])   # how far the loudest part of the window rises above the quiet floor
    V = V - V.mean(axis=1, keepdims=True)
    V /= np.linalg.norm(V, axis=1, keepdims=True) + 1e-9
    act = level > 0.5
    sim = V @ V.T
    gap = int(3.0 * sr / hop / step) + 2
    iu = np.triu_indices(len(V), gap)
    ok = (sim[iu] > 0.85) & act[iu[0]] & act[iu[1]]
    cand = sorted(zip(sim[iu][ok], iu[0][ok], iu[1][ok]), reverse=True)
    f, ev_, found, used = [], [], [], []
    L, pad = Wn * hop, 700
    for s, i, j in cand[:150]:
        if any(abs(i - a) < gap and abs(j - b) < gap for a, b in used):
            continue
        a0, b0 = int(starts[i]) * hop, int(starts[j]) * hop
        A = y[a0:a0 + L].astype(np.float64)
        Bs = y[max(0, b0 - pad):b0 + L + pad].astype(np.float64)
        if len(A) < L or len(Bs) < L + 8:
            continue
        N = len(Bs) + L
        corr = np.fft.irfft(np.fft.rfft(Bs, N) * np.conj(np.fft.rfft(A, N)), N)[: len(Bs) - L + 1]
        cs = np.concatenate([[0], np.cumsum(Bs ** 2)])
        energy = cs[L:L + len(corr)] - cs[:len(corr)]
        ncs = corr / np.sqrt((A ** 2).sum() * np.maximum(energy, 1e-9))
        k = int(np.argmax(ncs))
        nc = float(ncs[k])
        # a true copy matches in EVERY quarter of the window; steady tones only match by phase luck
        q = L // 4
        quarters = [float(np.dot(A[m * q:(m + 1) * q], Bs[k + m * q:k + (m + 1) * q]) / (np.linalg.norm(A[m * q:(m + 1) * q]) * np.linalg.norm(Bs[k + m * q:k + (m + 1) * q]) + 1e-9)) for m in range(4)]
        if nc > 0.93 and min(quarters) > 0.85:
            used.append((i, j))
            found.append((a0 / sr, b0 / sr, nc))
    for a, b, nc in found[:6]:
        ev_.append(ev(a, f"Audio here is an almost exact copy of the audio at {fmt_t(b)}", "alert", end=a + Wn * hop / sr))
        ev_.append(ev(b, f"Audio here is an almost exact copy of the audio at {fmt_t(a)}", "alert", end=b + Wn * hop / sr))
        f.append(finding("alert", f"{fmt_t(a)} and {fmt_t(b)} are the same sound (waveform match {nc * 100:.0f}%). A piece was copied and pasted."))
    if not found:
        f.append(finding("good", "No piece of audio is an exact copy of another piece."))
    else:
        f.append(finding("info", "Music loops, beeps and ringtones also repeat exactly, so judge this against the type of recording."))
    return result(95 if len(found) >= 2 else 80 if found else 3, 0.7, f, ev_, {"copied_pairs": len(found)})


# ---------------------------------------------------------------- 7. level
@engine(REG, "a_level", "Loudness & Clipping Consistency", 0.7,
        does="It tracks loudness over time and counts clipped samples. A part that was boosted, lowered or pasted from a louder recording shows as a step in loudness.",
        good="Loudness changes smoothly and there is no heavy clipping.",
        info="Loudness varies, as normal speech and music do.",
        bad="Loudness jumps by a large amount at certain moments, which suggests a section was edited or pasted from elsewhere.",
        limit="Natural speech is dynamic and a person can suddenly shout. This is only a supporting clue.")
def alevel(ctx):
    x = ctx["x"]
    db, step = frame_db(x, ctx["sr"])
    per = int(round(1.0 / step))
    nw = len(db) // per
    f, ev_, score = [], [], 0
    clip = float((np.abs(x) >= 0.999).mean())
    if clip > 0.001:
        score = max(score, 22)
        f.append(finding("info", f"{clip * 100:.2f}% of samples are clipped (recorded too loud or boosted)."))
    if nw >= 9:
        W = db[: nw * per].reshape(nw, per)
        loud = np.percentile(W, 75, axis=1)
        for i, d in step_changes(loud, 3, 9.0)[:4]:
            if np.median(loud[i:i + 3]) > -45 and np.median(loud[max(0, i - 3):i]) > -45:
                score = max(score, 38)
                f.append(finding("warn", f"Loudness jumps {abs(d):.0f} dB {'up' if d > 0 else 'down'} around {fmt_t(i)} and stays there."))
                ev_.append(ev(i, f"Loudness steps {abs(d):.0f} dB here", "warn"))
    if not f:
        f.append(finding("good", "Loudness is consistent and nothing is clipped."))
    return result(score, 0.45, f, ev_, {"clipped_pct": round(clip * 100, 3)})


# ---------------------------------------------------------------- 8. synthetic voice
@engine(REG, "a_synth", "AI Voice / Generated Audio Clues", 0.9,
        does="It looks for AI-voice tool names or content credentials in the file and for the unnaturally clean silence typical of text-to-speech output.",
        good="No AI marks, and the silences contain natural room noise.",
        info="The recording is unusually clean. Studio recordings and noise-reduced audio look like this too.",
        bad="The file declares an AI voice tool or credentials, so the voice was probably generated.",
        limit="A good cloned voice cannot be reliably detected by simple analysis. Without a marker this is only a weak hint.", recode=True)
def asynth(ctx):
    marks = ctx.get("ai_markers", [])
    if marks:
        return result(90, 0.9, [finding("alert", f"AI voice / generation markers in the file: {', '.join(marks)}.")], [ev(0, "File declares AI generation", "alert", kind="note")], {"markers": len(marks)})
    db, _ = frame_db(ctx["x"], ctx["sr"])
    if len(db) < 100:
        return result(0, 0.1, [finding("info", "Audio too short.")])
    quiet = db[db < np.percentile(db, 15)]
    pauses = float(np.median(quiet))
    sr0 = ff.fnum((ff.audio_stream(ctx["probe"]) or {}).get("sample_rate"), 44100)
    hint = 0.0
    f = []
    if -85 < pauses < -70:
        hint += 22
        f.append(finding("info", f"Pauses are extremely clean ({pauses:.0f} dBFS), cleaner than most real rooms."))
    if sr0 in (22050, 24000):
        hint += 12
        f.append(finding("info", f"Sample rate {sr0:.0f} Hz is common for text-to-speech engines."))
    if not f:
        f.append(finding("good", "Pauses contain natural room noise and no AI markers exist."))
    f.append(finding("info", "Heuristic only: cloned voices cannot be reliably detected from the waveform alone."))
    return result(hint, 0.3, f, [], {"pause_level_db": round(pauses, 1)})


AUDIO_ENGINES = REG
TRACK_ENGINES = [e for e in REG if e.ID.startswith("a_")]  # used for the soundtrack of a video


def spectrogram_png(x, sr, width=1200, height=320):
    from PIL import Image
    from ..utils import to_png
    S = stft_mag(x, 2048, 1024)
    P = 20 * np.log10(S + 1e-6)
    top = np.percentile(P, 99.5)
    v = np.clip((P - (top - 85)) / 85, 0, 1)
    v = v[:, : int(S.shape[1] * min(1.0, 20000 / (sr / 2)))].T[::-1]
    img = Image.fromarray(colormap(v)).resize((width, height), Image.BILINEAR)
    return to_png(img)


def loudness_series(x, sr):
    db, step = frame_db(x, sr, 250)
    t, v = downsample_max(db + 90, np.arange(len(db)) * step + step / 2, 600)
    return {"id": "loud", "label": "Loudness", "t": t, "v": v}
