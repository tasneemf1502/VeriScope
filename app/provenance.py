"""Digital Origin Tracer: builds clues, relationship graph, timeline and confidence from REAL stored data.
Nothing here is verified history: every item is labelled supported / uncertain / missing / contradictory,
and timeline events are labelled known / claimed (by the file or the user) / inferred."""
import html
import json
import time
from .engines.filecheck import EXT
from .utils import hamming


def _digits(s):
    return "".join(c for c in str(s) if c.isdigit())[:8]


def _pretty(s):
    s = str(s)
    return s[:10].replace(":", "-") + s[10:] if len(s) >= 10 and s[4] == ":" else s


def related(db, row, res):
    out = []
    for o in db.q("SELECT id,filename,sha256,phash,score,verdict,level,result,created FROM evidence WHERE id<>?", (row["id"],)):
        d, same = hamming(o["phash"], row["phash"]), o["sha256"] == row["sha256"]
        if not same and d > 14:
            continue
        ores, hints = json.loads(o["result"]), []
        if not same:
            if ores["size"] != res["size"]:
                hints.append(f"different size ({ores['size'][0]}x{ores['size'][1]} vs {res['size'][0]}x{res['size'][1]}): possible resize or crop")
            if ores.get("format") != res.get("format"):
                hints.append(f"different format ({ores.get('format')} vs {res.get('format')}): possible conversion")
            if abs(o["score"] - row["score"]) >= 15:
                hints.append(f"suspicion scores differ by {abs(o['score'] - row['score']):.0f} points: one copy may be edited")
        kind = "identical" if same else "near" if d <= 6 else "similar"
        label = {"identical": "Byte-identical copy", "near": f"Near-duplicate (distance {d}/64)", "similar": f"Visually similar (distance {d}/64)"}[kind]
        out.append({"id": o["id"], "filename": o["filename"], "kind": kind, "distance": d, "label": label, "hints": hints,
                    "score": o["score"], "verdict": o["verdict"], "level": o["level"], "earlier": o["id"] < row["id"]})
    return sorted(out, key=lambda x: x["distance"])


def build(db, eid):
    rows = db.q("SELECT * FROM evidence WHERE id=?", (eid,))
    if not rows:
        return None
    row = rows[0]
    res, src = json.loads(row["result"]), json.loads(row.get("source") or "{}")
    eng = {e["id"]: e for e in res["engines"]}
    meta, mm, fm = eng["metadata"].get("table", {}), eng["metadata"].get("metrics", {}), eng["filecheck"].get("metrics", {})
    ext = row["filename"].rsplit(".", 1)[-1].lower() if "." in row["filename"] else ""
    rel = related(db, row, res)
    clues = []

    def add(cat, label, value, status, note):
        clues.append({"id": len(clues), "category": cat, "label": label, "value": str(value), "status": status, "note": note})

    real, tail, q = fm.get("real_format"), fm.get("trailing_bytes", 0), fm.get("jpeg_quality")
    if EXT.get(ext) and real != EXT[ext]:
        add("File", "File type", f".{ext} but really {real}", "contradictory", "The name and the real content disagree. The file was probably renamed or converted.")
    else:
        add("File", "File type", f"{real} (matches .{ext})", "supported", "Extension and real content agree.")
    if tail > 16:
        add("File", "Extra data after image", f"{tail} bytes", "contradictory", "Unexplained bytes follow the image. It may have been modified or combined with another file.")
    if q:
        add("File", "JPEG save quality", f"about {q}", "supported", "Shows the file was saved as JPEG at this level. It does not show where the picture came from.")
    add("File", "SHA-256 fingerprint", row["sha256"][:24] + "...", "supported", "Recorded when the file was added. Any later change to the file changes this value.")
    cam = (meta.get("Make", "") + " " + meta.get("Model", "")).strip()
    ai, ed, cap, mod = mm.get("ai_markers", 0), mm.get("editor_markers", 0), meta.get("DateTimeOriginal"), meta.get("DateTime")
    if not meta:
        add("Metadata", "Embedded metadata", "none found", "missing", "No camera, date or software fields exist, so those cannot be checked. Chat apps and social media remove them.")
    else:
        if cam:
            clean = bool(cap) and not ai and not ed and not (mod and mod != cap)
            add("Metadata", "Camera make/model", cam, "supported" if clean else "uncertain", "Consistent with a camera original, but metadata can be edited." if clean else "Present, but other signs (edit tags, AI tags or date changes) weaken it. Metadata can be edited.")
        else:
            add("Metadata", "Camera make/model", "not recorded", "missing", "The file does not say which device created it.")
        if cap:
            add("Metadata", "Capture date (claimed)", _pretty(cap), "uncertain", "This is what the file claims. It is not verified and can be changed.")
        else:
            add("Metadata", "Capture date", "not recorded", "missing", "No capture date is stored.")
        if meta.get("Software"):
            add("Metadata", "Software tag", meta["Software"], "uncertain", "Suggests which program last saved the file. Tags can be forged or removed.")
        if mod and cap and mod != cap:
            add("Metadata", "Re-saved after capture", f"{_pretty(cap)} -> {_pretty(mod)}", "uncertain", "Modified time differs from capture time, so the file was probably saved again later.")
        if any(k.startswith("GPS") for k in meta):
            add("Metadata", "GPS location", "present", "uncertain", "A location is stored. It is a claim, not proof of where the picture was taken.")
    if ai:
        add("Metadata", "AI-generator or provenance tag", f"{ai} marker(s) found", "supported", "The file itself contains text linked to AI tools or content-credential standards.")
        if cam:
            add("Metadata", "Camera info and AI tag together", "both present", "contradictory", "A real camera record and an AI tag do not normally appear together. Metadata may have been tampered with.")
    if ed and not ai:
        add("Metadata", "Editing-software signature", f"{ed} marker(s) found", "uncertain", "The file mentions editing software. This suggests editing but cannot show what was changed.")
    has = bool(src.get("url") or src.get("author") or src.get("note") or src.get("date"))
    if has:
        add("Source", "Claimed source", (src.get("url") or src.get("author") or src.get("note"))[:80], "uncertain", "Typed in by an investigator. VeriScope has not verified it.")
        if src.get("date") and cap:
            same = _digits(src["date"]) == _digits(cap)
            add("Source", "Claimed date vs metadata date", f"{src['date']} vs {_pretty(cap)[:10]}", "supported" if same else "contradictory",
                "Both claims agree, but neither is verified." if same else "The date you entered differs from the date stored in the file.")
    else:
        add("Source", "Source information", "none entered", "missing", "No URL, author or note was entered. Add what you know in the Source information form.")
    close = [r for r in rel if r["kind"] in ("identical", "near")]
    if close:
        add("Content", "Other copies in VeriScope", f"{len(close)} found", "supported", "Perceptual hashes match another file you analyzed, so a relationship exists inside this workspace.")
    else:
        add("Content", "Other copies in VeriScope", "none found", "missing", "No earlier copy is available to compare against.")
    sig = [eng[k]["name"] for k in ("ela", "noise", "copymove") if k in eng and eng[k]["score"] >= 50]
    if sig:
        add("Content", "Local editing signals", ", ".join(sig), "uncertain", "Detected signals suggest parts of the image were changed. They are not proof.")

    cnt = {k: sum(1 for c in clues if c["status"] == k) for k in ("supported", "uncertain", "missing", "contradictory")}
    pts = cnt["supported"] * 2 + cnt["uncertain"] * .5 - cnt["contradictory"] * 3 - cnt["missing"] * .5
    pct = int(max(5, min(70, 30 + pts * 4)))
    if cnt["contradictory"]:
        pct = min(pct, 44)
    label = "Moderate" if pct >= 65 else "Weak" if pct >= 45 else "Very weak"
    conf = {"percent": pct, "label": label, "counts": cnt,
            "note": "Origin can never be 'verified' by clues inside one file. Only a trusted source record or the original capture device can verify it."}

    tl = []
    if cap:
        tl.append({"when": _pretty(cap), "kind": "claimed", "title": "Picture captured", "detail": "According to the file's own metadata. Not verified."})
    if src.get("date"):
        tl.append({"when": src["date"], "kind": "claimed", "title": "Date given by investigator", "detail": (src.get("note") or src.get("url") or src.get("author") or "")[:120]})
    if ai:
        tl.append({"when": None, "kind": "claimed", "title": "Created or processed with an AI tool", "detail": "AI-related tag found inside the file."})
    if ed:
        tl.append({"when": None, "kind": "claimed", "title": "Edited in editing software", "detail": (meta.get("Software") or "Editing-software signature found in the file.")})
    if q:
        tl.append({"when": None, "kind": "inferred", "title": f"Saved as JPEG (about quality {q})", "detail": "Inferred from the compression tables."})
    if not meta:
        tl.append({"when": None, "kind": "inferred", "title": "Metadata removed or never written", "detail": "Typical of screenshots, chat apps, social media or export tools."})
    if EXT.get(ext) and real != EXT[ext]:
        tl.append({"when": None, "kind": "inferred", "title": "Converted and renamed", "detail": f"Real format {real} but named .{ext}."})
    if sig:
        tl.append({"when": None, "kind": "inferred", "title": "Possible local editing", "detail": "Signals from " + ", ".join(sig) + ". Not proof."})
    for r in close[:3]:
        tl.append({"when": None, "kind": "inferred", "title": f"Related to #{r['id']} {r['filename']}", "detail": r["label"] + ("; " + "; ".join(r["hints"]) if r["hints"] else "")})
    if mod and mod != cap:
        tl.append({"when": _pretty(mod), "kind": "claimed", "title": "Last saved", "detail": "According to the file's metadata. Not verified editing history."})
    tl.append({"when": time.strftime("%Y-%m-%d %H:%M", time.localtime(row["created"])), "kind": "known", "title": "Added to VeriScope", "detail": "Hashes recorded and analysis run. This is the only event VeriScope itself witnessed."})

    nodes = [{"id": f"e{eid}", "label": row["filename"], "kind": "self", "level": row["level"], "score": row["score"], "evidence_id": eid}]
    edges = []
    for r in rel[:10]:
        nodes.append({"id": f"e{r['id']}", "label": r["filename"], "kind": r["kind"], "level": r["level"], "score": r["score"], "evidence_id": r["id"], "detail": r["label"] + (". " + "; ".join(r["hints"]) if r["hints"] else "")})
        edges.append({"from": f"e{eid}", "to": f"e{r['id']}", "label": r["kind"]})
    if has:
        nodes.append({"id": "src", "label": (src.get("url") or src.get("author") or src.get("note"))[:28], "kind": "source", "level": "info", "detail": "Source claimed by the investigator. Unverified."})
        edges.append({"from": "src", "to": f"e{eid}", "label": "claimed"})
    return {"id": eid, "filename": row["filename"], "status": row.get("status") or "Open", "source": src, "notes": row["notes"],
            "clues": clues, "related": rel, "graph": {"nodes": nodes, "edges": edges}, "timeline": tl, "confidence": conf,
            "score": row["score"], "verdict": row["verdict"]}


def export_html(p, row):
    e, kcol = html.escape, {"supported": "#1c8a4f", "uncertain": "#a66a00", "missing": "#4a5b6b", "contradictory": "#c62828"}
    cl = "".join(f"<tr><td>{e(c['category'])}</td><td>{e(c['label'])}</td><td>{e(c['value'])}</td><td style='color:{kcol[c['status']]}'><b>{c['status']}</b></td><td>{e(c['note'])}</td></tr>" for c in p["clues"])
    tl = "".join(f"<li><b>[{t['kind']}]</b> {e(t['when'] or 'time unknown')}: {e(t['title'])}. {e(t['detail'])}</li>" for t in p["timeline"])
    rl = "".join(f"<li>#{r['id']} {e(r['filename'])}: {e(r['label'])} {e('; '.join(r['hints']))}</li>" for r in p["related"]) or "<li>No related files in this workspace.</li>"
    s = p["source"]
    return f"""<!doctype html><meta charset=utf-8><title>Provenance summary #{p['id']}</title>
<style>body{{font:15px/1.5 Georgia,serif;max-width:900px;margin:30px auto;padding:0 20px;color:#14212b}}h1,h2{{font-family:system-ui}}table{{border-collapse:collapse;width:100%;font:13px system-ui}}td,th{{border:1px solid #ccd;padding:5px 8px;text-align:left;vertical-align:top}}.b{{padding:12px 16px;border-left:6px solid #22d3ee;background:#f3f5f8}}</style>
<h1>Digital Origin Tracer: provenance summary</h1><p>Evidence #{p['id']} <b>{e(p['filename'])}</b> | status: {e(p['status'])} | generated {time.strftime('%Y-%m-%d %H:%M')}</p>
<div class=b><b>Provenance confidence: {p['confidence']['label']} ({p['confidence']['percent']}%)</b><br>Supported {p['confidence']['counts']['supported']}, uncertain {p['confidence']['counts']['uncertain']}, missing {p['confidence']['counts']['missing']}, contradictory {p['confidence']['counts']['contradictory']}.<br><small>{e(p['confidence']['note'])}</small></div>
<h2>Investigator source information</h2><p>URL: {e(s.get('url') or '-')} | Author/source: {e(s.get('author') or '-')} | Date: {e(s.get('date') or '-')}<br>Notes: {e(s.get('note') or '-')}</p>
<h2>Origin clues</h2><table><tr><th>Type</th><th>Clue</th><th>Value</th><th>Status</th><th>Meaning</th></tr>{cl}</table>
<h2>Transformation timeline</h2><ul>{tl}</ul><p><small>known = witnessed by VeriScope; claimed = stated by the file or investigator, unverified; inferred = deduced from analysis signals.</small></p>
<h2>Related files in this workspace</h2><ul>{rl}</ul>
<p><small>This summary lists leads, not verified origin. Confirm with the original source before drawing conclusions.</small></p>"""
