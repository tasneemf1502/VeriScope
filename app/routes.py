import io
import json
import os
import time

import numpy as np
from flask import Blueprint, Response, current_app as app, jsonify, render_template, request, send_file
from PIL import Image
from werkzeug.utils import secure_filename

import shutil
import uuid

from . import assistant, explain, media, pipeline, provenance
from .media import fetch
from .engines import engine_info
from .media import audio as audio_mod, ff, video as video_mod
from .report import build_report
from .utils import colormap, hamming, hashes, phash, to_png

bp = Blueprint("api", __name__)
db = lambda: app.config["DB"]
STATUSES = ["Open", "In progress", "Needs review", "Closed"]


def _edir(eid):
    return os.path.join(app.config["DATA_DIR"], "evidence", str(int(eid)))


def _row(eid):
    r = db().q("SELECT * FROM evidence WHERE id=?", (eid,))
    return r[0] if r else None


def _full(row):
    res = json.loads(row["result"])
    res.update(id=row["id"], notes=row["notes"], created=row["created"], status=row.get("status") or "Open",
               source=json.loads(row.get("source") or "{}"), explanations=explain.build(res))
    return res


@bp.get("/")
def index():
    return render_template("index.html")


@bp.before_request
def _gate():
    """Optional shared password for public deployments (set APP_PASSWORD)."""
    pw = os.environ.get("APP_PASSWORD")
    if not pw or request.path == "/healthz":
        return None
    a = request.authorization
    if a and a.password == pw:
        return None
    return Response("Password required", 401, {"WWW-Authenticate": 'Basic realm="VeriScope"'})


@bp.get("/healthz")
def healthz():
    return jsonify(ok=True)


@bp.get("/api/capabilities")
def capabilities():
    return jsonify(ffmpeg=ff.available(), ytdlp=fetch.ytdlp_available(), platforms=sorted(set(fetch.PLATFORMS.values())), max_upload_mb=app.config["MAX_UPLOAD_MB"],
                   max_video_seconds=int(ff.MAX_VIDEO_S), max_audio_seconds=int(ff.MAX_AUDIO_S), ai=assistant.status().get("configured", False),
                   formats={"image": sorted(media.IMAGE_EXT), "video": sorted(media.VIDEO_EXT), "audio": sorted(media.AUDIO_EXT)})


@bp.post("/api/analyze")
def analyze():
    """Starts a background job from an uploaded file or a link and returns its id; poll /api/jobs/<id>."""
    data_dir, database, jobs = app.config["DATA_DIR"], db(), app.config["JOBS"]
    case_id = int(request.form.get("case_id") or 1)
    limit = app.config["MAX_UPLOAD_MB"] * 1024 * 1024
    url = (request.form.get("url") or "").strip()
    f = request.files.get("file")
    if url:
        def work(progress):
            tmp = os.path.join(data_dir, "uploads", uuid.uuid4().hex)
            os.makedirs(tmp)
            try:
                path, name, src, plat = fetch.fetch(url, tmp, limit, progress)
                return pipeline.ingest(database, data_dir, path, name, case_id, progress, src, plat)
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
        return jsonify(job=jobs.start(work, url[:80]))
    if not f or not f.filename:
        return jsonify(error="Choose a file or paste a link first"), 400
    name = secure_filename(f.filename) or "upload"
    if name.rsplit(".", 1)[-1].lower() not in media.ALLOWED:
        return jsonify(error="Supported: images (" + ", ".join(sorted(media.IMAGE_EXT)) + "), video (" + ", ".join(sorted(media.VIDEO_EXT)) + "), audio (" + ", ".join(sorted(media.AUDIO_EXT)) + ")"), 400
    tmp = os.path.join(data_dir, "uploads", uuid.uuid4().hex)
    os.makedirs(tmp)
    path = os.path.join(tmp, name)
    f.save(path)

    def work(progress):
        try:
            return pipeline.ingest(database, data_dir, path, name, case_id, progress)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    return jsonify(job=jobs.start(work, name))


@bp.get("/api/jobs/<jid>")
def job(jid):
    j = app.config["JOBS"].get(jid)
    return (jsonify(j), 200) if j else (jsonify(error="Unknown job"), 404)


@bp.get("/api/evidence/<int:eid>/media")
def evidence_media(eid):
    d = _edir(eid)
    fn = next((x for x in os.listdir(d) if x.startswith("media.")), None) if os.path.isdir(d) else None
    return send_file(os.path.join(d, fn), conditional=True) if fn else ("", 404)


@bp.get("/api/stats")
def stats():
    return jsonify(db().stats())


@bp.get("/api/engines")
def engines():
    out = engine_info()
    for e in out:
        e.update(does=explain.T[e["id"]]["does"], limit=explain.T[e["id"]]["limit"], media="image")
    for kind, reg in (("video", video_mod.REG), ("audio", audio_mod.REG)):
        for e in reg:
            out.append(dict(id=e.ID, name=e.NAME, weight=e.WEIGHT, doc="", does=e.EXPLAIN["does"], limit=e.EXPLAIN["limit"], media=kind))
    return jsonify(out)


@bp.get("/api/evidence")
def evidence_list():
    case = request.args.get("case")
    sql = ("SELECT e.id,e.filename,e.score,e.verdict,e.level,e.sha256,e.size,e.created,e.case_id,e.status,e.kind,c.name case_name "
           "FROM evidence e JOIN cases c ON c.id=e.case_id")
    rows = db().q(sql + (" WHERE e.case_id=? " if case else " ") + "ORDER BY e.id DESC", (case,) if case else ())
    for r in rows:
        r["ext"] = r["filename"].rsplit(".", 1)[-1].upper() if "." in r["filename"] else "?"
    return jsonify(rows)


@bp.get("/api/evidence/<int:eid>")
def evidence_get(eid):
    row = _row(eid)
    if not row:
        return jsonify(error="Evidence not found"), 404
    db().log(eid, "VIEWED", "")
    return jsonify(_full(row))


@bp.post("/api/evidence/<int:eid>/notes")
def evidence_notes(eid):
    db().run("UPDATE evidence SET notes=? WHERE id=?", ((request.get_json(silent=True) or {}).get("notes", ""), eid))
    db().log(eid, "NOTE", "Analyst note updated")
    return jsonify(ok=True)


@bp.post("/api/evidence/<int:eid>/move")
def evidence_move(eid):
    cid = int((request.get_json(silent=True) or {}).get("case_id", 1))
    db().run("UPDATE evidence SET case_id=? WHERE id=?", (cid, eid))
    db().log(eid, "MOVED", f"to case {cid}")
    return jsonify(ok=True)


@bp.post("/api/evidence/<int:eid>/source")
def evidence_source(eid):
    j = request.get_json(silent=True) or {}
    src = {k: str(j.get(k, "")).strip()[:500] for k in ("url", "author", "date", "note")}
    db().run("UPDATE evidence SET source=? WHERE id=?", (json.dumps(src), eid))
    db().log(eid, "SOURCE", "Source information updated")
    return jsonify(ok=True)


@bp.post("/api/evidence/<int:eid>/status")
def evidence_status(eid):
    s = (request.get_json(silent=True) or {}).get("status", "Open")
    if s not in STATUSES:
        return jsonify(error="Unknown status"), 400
    db().run("UPDATE evidence SET status=? WHERE id=?", (s, eid))
    db().log(eid, "STATUS", s)
    return jsonify(ok=True)


@bp.delete("/api/evidence/<int:eid>")
def evidence_delete(eid):
    db().log(eid, "DELETED", "Evidence removed")
    db().run("DELETE FROM evidence WHERE id=?", (eid,))
    d = _edir(eid)
    if os.path.isdir(d):
        for fn in os.listdir(d):
            os.remove(os.path.join(d, fn))
        os.rmdir(d)
    return jsonify(ok=True)


@bp.get("/api/evidence/<int:eid>/img/<name>")
def evidence_img(eid, name):
    p = os.path.join(_edir(eid), secure_filename(name) + ".png")
    return send_file(p, mimetype="image/png") if os.path.exists(p) else ("", 404)


@bp.get("/api/evidence/<int:eid>/report")
def report(eid):
    row = _row(eid)
    if not row:
        return "Not found", 404
    log = db().q("SELECT * FROM custody WHERE evidence_id=? ORDER BY id", (eid,))
    db().log(eid, "REPORT", "HTML report generated")
    html = build_report(row, json.loads(row["result"]), log, _edir(eid))
    hd = {"Content-Disposition": f"attachment; filename=veriscope_report_{eid}.html"} if request.args.get("dl") else {}
    return Response(html, mimetype="text/html", headers=hd)


@bp.get("/api/evidence/<int:eid>/provenance")
def prov(eid):
    p = provenance.build(db(), eid)
    return (jsonify(p), 200) if p else (jsonify(error="Evidence not found"), 404)


@bp.get("/api/evidence/<int:eid>/provenance/export")
def prov_export(eid):
    p = provenance.build(db(), eid)
    if not p:
        return "Not found", 404
    db().log(eid, "PROVENANCE", "Provenance summary exported")
    hd = {"Content-Disposition": f"attachment; filename=provenance_summary_{eid}.html"} if request.args.get("dl") else {}
    return Response(provenance.export_html(p, _row(eid)), mimetype="text/html", headers=hd)


@bp.get("/api/cases")
def cases():
    return jsonify(db().q("SELECT c.*, (SELECT COUNT(*) FROM evidence e WHERE e.case_id=c.id) items, (SELECT ROUND(AVG(score),1) FROM evidence e WHERE e.case_id=c.id) avg FROM cases c ORDER BY id"))


@bp.post("/api/cases")
def case_add():
    j = request.get_json(silent=True) or {}
    if not str(j.get("name", "")).strip():
        return jsonify(error="Case name is required"), 400
    return jsonify(id=db().run("INSERT INTO cases(name,description,created) VALUES(?,?,?)", (j["name"].strip(), j.get("description", ""), time.time())))


@bp.get("/api/compare")
def compare():
    a, b = _row(request.args.get("a", 0)), _row(request.args.get("b", 0))
    if not a or not b:
        return jsonify(error="Pick two evidence items"), 400
    if a["kind"] != b["kind"]:
        return jsonify(error="Pick two files of the same type (image with image, video with video, audio with audio)"), 400
    ra, rb = json.loads(a["result"]), json.loads(b["result"])
    d = hamming(a["phash"], b["phash"])
    ia, ib = (Image.open(os.path.join(_edir(x["id"]), "original.png")).convert("L").resize((128, 128)) for x in (a, b))
    mae = float(np.abs(np.asarray(ia, float) - np.asarray(ib, float)).mean())
    sim = round(max(0, 100 - d / 64 * 160), 1)
    same = a["sha256"] == b["sha256"]
    concl = ("Byte-identical files." if same else "Near-duplicate: same picture, probably re-saved, resized or edited." if d <= 6
             else "Similar composition: may share a source." if d <= 14 else "Different images: no visual relationship found.")
    diffs = []
    if ra["size"] != rb["size"]:
        diffs.append(f"Size differs: {ra['size'][0]}x{ra['size'][1]} vs {rb['size'][0]}x{rb['size'][1]}")
    if ra.get("format") != rb.get("format"):
        diffs.append(f"Format differs: {ra.get('format')} vs {rb.get('format')}")
    if a["size"] != b["size"]:
        diffs.append(f"File size differs: {a['size']} vs {b['size']} bytes")
    if not same:
        diffs.append("SHA-256 differs, so the files are not byte-identical")
    ma, mb = ({k: v for k, v in next(e for e in r["engines"] if e["id"] == "metadata").get("table", {}).items() if k in ("Make", "Model", "Software", "DateTime", "DateTimeOriginal")} for r in (ra, rb))
    for k in sorted(set(ma) | set(mb)):
        if ma.get(k) != mb.get(k):
            diffs.append(f"Metadata '{k}': {ma.get(k, 'missing')} vs {mb.get(k, 'missing')}")
    deltas = [{"name": x["name"], "a": x["score"], "b": y["score"]} for x, y in zip(ra["engines"], rb["engines"])]
    return jsonify(distance=d, similarity=sim, mean_pixel_diff=round(mae, 1), conclusion=concl, differences=diffs, deltas=deltas,
                   a={"id": a["id"], "filename": a["filename"], "score": a["score"]}, b={"id": b["id"], "filename": b["filename"], "score": b["score"]})


@bp.get("/api/compare/diff")
def compare_diff():
    try:
        ia, ib = (Image.open(os.path.join(_edir(int(request.args[k])), "original.png")).convert("L").resize((320, 240)) for k in "ab")
    except (KeyError, ValueError, OSError):
        return "", 404
    d = np.abs(np.asarray(ia, float) - np.asarray(ib, float))
    return Response(to_png(colormap(d / (d.max() + 1e-9))), mimetype="image/png")


@bp.get("/api/custody")
def custody():
    return jsonify(db().q("SELECT c.*, e.filename FROM custody c LEFT JOIN evidence e ON e.id=c.evidence_id ORDER BY c.id DESC LIMIT 200"))


def _context(eid, mode):
    row = _row(eid) if eid else None
    if not row:
        return ""
    r = json.loads(row["result"])
    meta = next(e for e in r["engines"] if e["id"] == "metadata").get("table", {})
    ctx = {"file": row["filename"], "overall_score": r["score"], "verdict": r["verdict"], "analysis_confidence_pct": r["confidence"], "summary": r["summary"],
           "engines": [{"name": e["name"], "score": e["score"], "confidence": e["confidence"], "findings": [f["text"] for f in e["findings"]][:4], "metrics": e.get("metrics", {})} for e in r["engines"]],
           "metadata_fields": dict(list(meta.items())[:20]), "matches_in_workspace": r.get("matches", [])[:5],
           "media_type": r.get("media_type", "image"), "duration_s": r.get("duration"), "source": r.get("source"), "platform_note": r.get("notice"),
           "edit_points": [{"time_s": p["t"], "level": p["level"], "what": p["title"], "checks_agreeing": p["agree"]} for p in r.get("edit_points", [])[:15]]}
    if mode == "origin":
        p = provenance.build(db(), eid)
        ctx["provenance"] = {"confidence": p["confidence"], "clues": [{k: c[k] for k in ("label", "value", "status", "note")} for c in p["clues"]],
                             "timeline": p["timeline"], "related_files": [{k: x[k] for k in ("id", "filename", "label", "hints")} for x in p["related"]], "investigator_source": p["source"]}
    return json.dumps(ctx, indent=1)[:9000]


@bp.get("/api/assistant/status")
def assistant_status():
    return jsonify(assistant.status())


@bp.get("/api/assistant/test")
def assistant_test():
    return jsonify(assistant.diagnose())


@bp.post("/api/assistant")
def assistant_chat():
    j = request.get_json(silent=True) or {}
    msg = str(j.get("message", "")).strip()
    if not msg:
        return jsonify(error="Type a question first"), 400
    mode = "origin" if j.get("mode") == "origin" else "forensic"
    text, err = assistant.ask(msg[:2000], j.get("history"), _context(j.get("evidence_id"), mode), mode)
    return (jsonify(error=err), 502) if err else jsonify(reply=text)
