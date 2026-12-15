"""Minimal MP4 / MOV box reader: enough to expose edit lists, timestamps and box order (no external library)."""
import datetime
import os
import struct

CONTAINERS = {b"moov", b"trak", b"mdia", b"edts"}
EPOCH = datetime.datetime(1904, 1, 1, tzinfo=datetime.timezone.utc)


def _iso(sec):
    if not sec:
        return None
    try:
        return (EPOCH + datetime.timedelta(seconds=sec)).strftime("%Y-%m-%d %H:%M:%S")
    except (OverflowError, ValueError):
        return None


def _walk(f, start, end, out, trak, depth=0):
    pos = start
    while pos + 8 <= end and depth < 6:
        f.seek(pos)
        hdr = f.read(8)
        if len(hdr) < 8:
            break
        size, typ = struct.unpack(">I4s", hdr)
        hlen = 8
        if size == 1:
            size = struct.unpack(">Q", f.read(8))[0]
            hlen = 16
        elif size == 0:
            size = end - pos
        if size < hlen or pos + size > end:
            if depth == 0:
                out["broken_tail"] = end - pos
            break
        if depth == 0:
            out["top"].append((typ.decode("latin-1"), size, pos))
        body, blen = pos + hlen, size - hlen
        if typ in CONTAINERS:
            t = trak
            if typ == b"trak":
                t = {"edits": [], "handler": None}
                out["tracks"].append(t)
            _walk(f, body, pos + size, out, t, depth + 1)
        elif typ == b"mvhd" and blen >= 20:
            f.seek(body)
            d = f.read(min(blen, 32))
            v = d[0]
            if v == 1:
                c, m, ts, du = struct.unpack(">QQIQ", d[4:32])
            else:
                c, m, ts, du = struct.unpack(">IIII", d[4:20])
            out["mvhd"] = {"created": _iso(c), "modified": _iso(m), "timescale": ts, "duration": du / ts if ts else None}
        elif typ == b"mdhd" and trak is not None and blen >= 20:
            f.seek(body)
            d = f.read(min(blen, 32))
            v = d[0]
            if v == 1:
                c, m, ts, du = struct.unpack(">QQIQ", d[4:32])
            else:
                c, m, ts, du = struct.unpack(">IIII", d[4:20])
            trak["mdhd"] = {"created": _iso(c), "modified": _iso(m), "timescale": ts, "duration": du / ts if ts else None}
        elif typ == b"hdlr" and trak is not None and blen >= 12:
            f.seek(body + 8)
            trak["handler"] = f.read(4).decode("latin-1")
        elif typ == b"elst" and trak is not None and blen >= 8:
            f.seek(body)
            d = f.read(min(blen, 8 + 20 * 64))
            v, n = d[0], struct.unpack(">I", d[4:8])[0]
            es = 20 if v == 1 else 12
            for i in range(min(n, 64)):
                e = d[8 + i * es: 8 + (i + 1) * es]
                if len(e) < es:
                    break
                dur, mt = struct.unpack(">Qq", e[:16]) if v == 1 else struct.unpack(">Ii", e[:8])
                trak["edits"].append({"duration": dur, "media_time": mt})
        pos += size


def parse(path):
    """Returns None for non-MP4 files, else a dict with top-level order, mvhd, tracks and edit lists."""
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        head = f.read(12)
        if len(head) < 12 or head[4:8] not in (b"ftyp", b"moov", b"mdat", b"free", b"wide", b"skip"):
            return None
        out = {"top": [], "tracks": [], "mvhd": None, "brand": head[8:12].decode("latin-1") if head[4:8] == b"ftyp" else None}
        _walk(f, 0, size, out, None)
    names = [t for t, _, _ in out["top"]]
    out["moov_first"] = bool(names and "moov" in names and "mdat" in names and names.index("moov") < names.index("mdat"))
    out["mdat_count"] = names.count("mdat")
    out["moov_count"] = names.count("moov")
    return out
