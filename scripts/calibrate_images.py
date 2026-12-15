"""Calibration harness for the image checks.

Usage: python3 scripts/calibrate_images.py DIR_WITH_REAL_JPEGS [--quiet]

Builds, from real camera photos, (a) genuine files as people really share them (original, EXIF stripped, re-saved,
resized, WhatsApp-style) and (b) edited files (splice, clone, retouch). It prints the score of each and the
false-positive / detection rates, so threshold changes can be judged on evidence instead of guesses.
"""
import glob, io, os, random, sys, time
import numpy as np
from PIL import Image, ImageFilter, ImageEnhance
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app.engines import analyze_bytes

random.seed(7)
np.random.seed(7)


def jpg(im, q=90, exif=None):
    b = io.BytesIO(); im.save(b, "JPEG", quality=q, **({"exif": exif} if exif else {})); return b.getvalue()


def patch_box(im, frac, rnd):
    w, h = im.size; s = int((frac * w * h) ** 0.5); s = max(48, min(s, min(w, h) // 2))
    x, y = rnd.randint(0, w - s), rnd.randint(0, h - s); return x, y, s


def splice(a, b, rnd, feather=False):
    a = a.copy(); x, y, s = patch_box(a, 0.06, rnd)
    bw, bh = b.size; sx, sy = rnd.randint(0, max(0, bw - s)), rnd.randint(0, max(0, bh - s))
    p = b.crop((sx, sy, sx + s, sy + s)).resize((s, s))
    if feather:
        m = Image.new("L", (s, s), 0); m.paste(255, (s // 8, s // 8, s - s // 8, s - s // 8)); m = m.filter(ImageFilter.GaussianBlur(s // 10))
        a.paste(p, (x, y), m)
    else:
        a.paste(p, (x, y))
    return a


def clone(a, rnd):
    a = a.copy(); x, y, s = patch_box(a, 0.05, rnd); p = a.crop((x, y, x + s, y + s))
    for _ in range(30):
        x2, y2 = rnd.randint(0, a.size[0] - s), rnd.randint(0, a.size[1] - s)
        if abs(x2 - x) > s or abs(y2 - y) > s:
            break
    a.paste(p, (x2, y2)); return a


def retouch(a, rnd):
    a = a.copy(); x, y, s = patch_box(a, 0.05, rnd); p = a.crop((x, y, x + s, y + s))
    p = p.filter(ImageFilter.GaussianBlur(3)); p = ImageEnhance.Brightness(p).enhance(1.25); a.paste(p, (x, y)); return a


def main(d, quiet=False):
    files = sorted(glob.glob(os.path.join(d, "**", "*.jpg"), recursive=True))
    files = [f for f in files if os.path.getsize(f) > 90_000 and "invalid" not in f and "corrupted" not in f]
    random.Random(1).shuffle(files)
    files = files[:int(os.environ.get('BASES', 12))]
    bases = []
    for f in files:
        try:
            im = Image.open(f); im.load(); exif = im.info.get("exif"); bases.append((os.path.basename(f), im.convert("RGB"), open(f, "rb").read(), exif))
        except Exception:
            pass
    cases = []  # (label, truth, bytes, name)
    rnd = random.Random(3)
    for i, (n, im, raw, exif) in enumerate(bases):
        cases.append((f"{n} [original]", 0, raw, n))
        cases.append((f"{n} [no-exif q90]", 0, jpg(im, 90), "a.jpg"))
        sm = im.copy(); sm.thumbnail((1600, 1600)); cases.append((f"{n} [whatsapp 1600 q75]", 0, jpg(sm, 75), "b.jpg"))
        h = im.resize((im.width // 2, im.height // 2), Image.LANCZOS); cases.append((f"{n} [half size q85]", 0, jpg(h, 85), "c.jpg"))
        other = bases[(i + 1) % len(bases)][1]
        w = im.copy()
        if min(w.size) >= 300:
            cases.append((f"{n} [SPLICE]", 1, jpg(splice(w, other, rnd), 90), "s.jpg"))
            cases.append((f"{n} [SPLICE feathered]", 1, jpg(splice(w, other, rnd, True), 90), "sf.jpg"))
            cases.append((f"{n} [CLONE]", 1, jpg(clone(w, rnd), 90), "cl.jpg"))
            cases.append((f"{n} [RETOUCH]", 1, jpg(retouch(w, rnd), 90), "r.jpg"))
    fp = tp = nn = pp = 0; t0 = time.time(); rows = []
    for lab, truth, raw, name in cases:
        r, _ = analyze_bytes(raw, name)
        s = r["score"]; rows.append((lab, truth, s, {e["id"][:4]: int(e["score"]) for e in r["engines"]}))
        if truth == 0:
            nn += 1; fp += s >= 50
        else:
            pp += 1; tp += s >= 50
    if not quiet:
        for lab, truth, s, per in rows:
            flag = "  <-- WRONG" if (truth == 0 and s >= 50) or (truth == 1 and s < 30) else ""
            print(f"{'EDIT' if truth else 'real'} {s:5.1f}  {lab:58s} {per}{flag}")
    gs = [s for _, t, s, _ in rows if t == 0]; es = [s for _, t, s, _ in rows if t == 1]
    print(f"\ngenuine files: {nn}, flagged >=50: {fp} ({100*fp/max(nn,1):.0f}%), mean score {np.mean(gs):.1f}, max {max(gs):.1f}")
    print(f"edited files:  {pp}, flagged >=50: {tp} ({100*tp/max(pp,1):.0f}%), mean score {np.mean(es):.1f}, min {min(es):.1f}   [{time.time()-t0:.0f}s]")


if __name__ == "__main__":
    main(sys.argv[1], "--quiet" in sys.argv)
