"""SQLite persistence: cases, evidence, chain-of-custody log."""
import json
import os
import sqlite3
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS cases(id INTEGER PRIMARY KEY, name TEXT, description TEXT, created REAL);
CREATE TABLE IF NOT EXISTS evidence(id INTEGER PRIMARY KEY, case_id INTEGER, filename TEXT, sha256 TEXT, md5 TEXT,
  phash TEXT, size INTEGER, score REAL, verdict TEXT, level TEXT, result TEXT, notes TEXT DEFAULT '', created REAL,
  source TEXT DEFAULT '{}', status TEXT DEFAULT 'Open', kind TEXT DEFAULT 'image');
CREATE TABLE IF NOT EXISTS custody(id INTEGER PRIMARY KEY, evidence_id INTEGER, ts REAL, action TEXT, detail TEXT);
"""


class DB:
    def __init__(self, path):
        self.path = path
        with self.conn() as c:
            c.executescript(SCHEMA)
            cols = [r[1] for r in c.execute('PRAGMA table_info(evidence)')]
            for n, d in (('source', "TEXT DEFAULT '{}'"), ('status', "TEXT DEFAULT 'Open'"), ('kind', "TEXT DEFAULT 'image'")):
                if n not in cols:
                    c.execute(f'ALTER TABLE evidence ADD COLUMN {n} {d}')
            if not c.execute("SELECT 1 FROM cases").fetchone():
                c.execute("INSERT INTO cases(name,description,created) VALUES('Unsorted','Default case',?)", (time.time(),))

    def conn(self):
        c = sqlite3.connect(self.path)
        c.row_factory = sqlite3.Row
        return c

    def q(self, sql, args=()):
        with self.conn() as c:
            return [dict(r) for r in c.execute(sql, args).fetchall()]

    def run(self, sql, args=()):
        with self.conn() as c:
            return c.execute(sql, args).lastrowid

    def log(self, evidence_id, action, detail=""):
        self.run("INSERT INTO custody(evidence_id,ts,action,detail) VALUES(?,?,?,?)", (evidence_id, time.time(), action, detail))

    def add_evidence(self, case_id, filename, h, ph, size, result, kind="image", source=None):
        eid = self.run("INSERT INTO evidence(case_id,filename,sha256,md5,phash,size,score,verdict,level,result,created,kind,source) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (case_id, filename, h["sha256"], h["md5"], ph, size, result["score"], result["verdict"], result["level"], json.dumps(result), time.time(), kind,
                        json.dumps(source or {})))
        self.log(eid, "INGESTED", f"{filename} sha256={h['sha256'][:16]}…")
        self.log(eid, "ANALYZED", f"{result['verdict']} ({result['score']})")
        return eid

    def stats(self):
        rows = self.q("SELECT id,filename,score,verdict,level,result,created,kind FROM evidence ORDER BY id")
        dist, eng, flags = {}, {}, {}
        for r in rows:
            dist[r["verdict"]] = dist.get(r["verdict"], 0) + 1
            res = json.loads(r["result"])
            for e in res["engines"]:
                eng.setdefault(e["name"], []).append(e["score"])
                for f in e["findings"]:
                    if f["level"] == "alert":
                        flags[e["name"]] = flags.get(e["name"], 0) + 1
        return {"total": len(rows), "cases": self.q("SELECT COUNT(*) n FROM cases")[0]["n"],
                "avg_score": round(sum(r["score"] for r in rows) / len(rows), 1) if rows else 0,
                "flagged": sum(1 for r in rows if r["score"] >= 50),
                "kinds": {k: sum(1 for r in rows if (r["kind"] or "image") == k) for k in ("image", "video", "audio")},
                "edit_points": sum(len([p for p in json.loads(r["result"]).get("edit_points", []) if p.get("kind") == "edit"]) for r in rows),
                "verdicts": dist, "engine_avg": {k: round(sum(v) / len(v), 1) for k, v in eng.items()},
                "engine_alerts": flags, "timeline": [{"id": r["id"], "score": r["score"], "name": r["filename"]} for r in rows[-20:]],
                "recent": [{k: r[k] for k in ("id", "filename", "score", "verdict", "level", "created", "kind")} for r in rows[-6:][::-1]],
                "duplicates": self.q("SELECT COUNT(*) n FROM (SELECT sha256 FROM evidence GROUP BY sha256 HAVING COUNT(*)>1)")[0]["n"],
                "activity": self.q("SELECT c.*, e.filename FROM custody c LEFT JOIN evidence e ON e.id=c.evidence_id ORDER BY c.id DESC LIMIT 8")}
