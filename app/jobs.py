"""Tiny in-memory job runner: analysis runs in a background thread so uploads never time out; the browser polls for progress."""
import threading
import time
import uuid


class Jobs:
    def __init__(self, parallel=2):
        self.d, self.lock, self.sem = {}, threading.Lock(), threading.Semaphore(parallel)

    def start(self, fn, label=""):
        self._gc()
        jid = uuid.uuid4().hex[:12]
        self.d[jid] = {"id": jid, "state": "queued", "step": "Waiting in line", "pct": 0.0, "label": label, "created": time.time()}

        def progress(msg, pct=None):
            j = self.d[jid]
            j["step"] = msg
            if pct is not None:
                j["pct"] = round(float(pct), 3)

        def run():
            with self.sem:
                self.d[jid]["state"] = "running"
                try:
                    out = fn(progress)
                    self.d[jid].update(state="done", pct=1.0, step="Done", **(out or {}))
                except Exception as e:  # shown to the user, so keep it readable
                    self.d[jid].update(state="error", error=str(e) or e.__class__.__name__)

        threading.Thread(target=run, daemon=True).start()
        return jid

    def get(self, jid):
        return self.d.get(jid)

    def _gc(self):
        cut = time.time() - 7200
        for k in [k for k, v in self.d.items() if v["created"] < cut]:
            self.d.pop(k, None)
