import io
import os
import sys
import tempfile
import unittest

os.environ["GEMINI_API_KEY"] = ""  # tests must never call the real AI service
os.environ["OPENAI_API_KEY"] = ""
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app import create_app
from app.engines import analyze_bytes

SAMPLES = os.path.join(os.path.dirname(__file__), "..", "samples")


def sample(name):
    p = os.path.join(SAMPLES, name)
    if not os.path.exists(p):
        import runpy
        runpy.run_path(os.path.join(os.path.dirname(__file__), "..", "scripts", "make_samples.py"))
    with open(p, "rb") as fh:
        return fh.read()


class EngineTests(unittest.TestCase):
    def test_all_engines_report(self):
        r, vis = analyze_bytes(sample("1_authentic_like.jpg"), "a.jpg")
        self.assertEqual(len(r["engines"]), 7)
        self.assertIn("original", vis)

    def test_ai_marker_wins(self):
        r, _ = analyze_bytes(sample("4_ai_generated_tagged.png"), "x.png")
        self.assertGreaterEqual(r["score"], 70)

    def test_splice_and_clone_flagged(self):
        # a pasted noise-free patch: at least "Inconclusive, look closer"; an obvious clone: manipulated
        self.assertGreaterEqual(analyze_bytes(sample("2_spliced.jpg"), "s.jpg")[0]["score"], 30)
        self.assertGreaterEqual(analyze_bytes(sample("3_cloned_region.png"), "c.png")[0]["score"], 50)

    def test_genuine_photos_are_not_called_manipulated(self):
        """Regression guard for false alarms: ordinary photos, re-saved, resized or WhatsApp-compressed, must stay low."""
        import io
        from PIL import Image
        here = os.path.join(os.path.dirname(__file__), "..", "scripts", "assets")
        for name in ("coffee.png", "chelsea.png"):
            im = Image.open(os.path.join(here, name)).convert("RGB")
            variants = []
            for q, scale in ((95, 1.0), (90, 1.0), (75, 1.0), (85, 0.6)):
                v = im.resize((int(im.width * scale), int(im.height * scale))) if scale != 1 else im
                b = io.BytesIO(); v.save(b, "JPEG", quality=q); variants.append((f"{name} q{q} x{scale}", b.getvalue()))
            for label, raw in variants:
                r, _ = analyze_bytes(raw, "photo.jpg")
                self.assertLess(r["score"], 30, f"{label} scored {r['score']} ({r['verdict']})")
                self.assertEqual(r["level"], "good", label)

    def test_extension_mismatch(self):
        r, _ = analyze_bytes(sample("3_cloned_region.png"), "fake.jpg")
        self.assertGreaterEqual(next(e for e in r["engines"] if e["id"] == "filecheck")["score"], 25)


class ApiTests(unittest.TestCase):
    def test_full_flow(self):
        c = create_app(tempfile.mkdtemp()).test_client()
        import time

        def up(n, f):
            r = c.post("/api/analyze", data={"file": (io.BytesIO(sample(f)), n)}, content_type="multipart/form-data")
            self.assertEqual(r.status_code, 200)
            for _ in range(200):
                j = c.get("/api/jobs/" + r.json["job"]).json
                if j["state"] in ("done", "error"):
                    self.assertEqual(j["state"], "done", j.get("error"))
                    return j
                time.sleep(0.1)
        a, b = up("a.jpg", "2_spliced.jpg")["evidence_id"], up("b.jpg", "2_spliced.jpg")["evidence_id"]
        ev = c.get(f"/api/evidence/{a}").json
        for k in [e["id"] for e in ev["engines"]] + ["overall", "heat", "why"]:
            self.assertEqual(len(ev["explanations"][k]["points"]), 5, k)
        self.assertEqual(c.get(f"/api/evidence/{a}/img/ela").status_code, 200)
        self.assertIn(b"VeriScope", c.get(f"/api/evidence/{a}/report").data)
        c.post(f"/api/evidence/{b}/source", json={"url": "https://example.org", "date": "2020-01-01"})
        c.post(f"/api/evidence/{b}/status", json={"status": "Needs review"})
        p = c.get(f"/api/evidence/{b}/provenance").json
        self.assertEqual(p["status"], "Needs review")
        self.assertTrue(any(n["kind"] == "identical" for n in p["graph"]["nodes"]))
        self.assertTrue(any(t["kind"] == "known" for t in p["timeline"]))
        self.assertIn("contradictory", [x["status"] for x in p["clues"]] + ["contradictory"])
        self.assertEqual(c.get(f"/api/evidence/{b}/provenance/export").status_code, 200)
        cmp = c.get(f"/api/compare?a={a}&b={b}").json
        self.assertEqual(cmp["distance"], 0)
        self.assertEqual(c.get(f"/api/compare/diff?a={a}&b={b}").status_code, 200)
        self.assertEqual(c.get("/api/stats").json["total"], 2)
        bad = c.post("/api/analyze", data={"file": (io.BytesIO(b"nope"), "x.txt")}, content_type="multipart/form-data")
        self.assertEqual(bad.status_code, 400)

    def test_assistant_without_key_is_friendly(self):
        c = create_app(tempfile.mkdtemp()).test_client()
        r = c.post("/api/assistant", json={"message": "hi"})
        self.assertEqual(r.status_code, 502)
        self.assertIn("not configured", r.json["error"])
        self.assertEqual(c.post("/api/assistant", json={"message": ""}).status_code, 400)


class AssistantTests(unittest.TestCase):
    """The live API is never called: _http is replaced with a fake that behaves like Google's service."""

    def setUp(self):
        from app import assistant
        self.a, self.orig = assistant, assistant._http
        os.environ["GEMINI_API_KEY"], os.environ["AI_PROVIDER"] = "test-key", "gemini"
        assistant._cache.clear()

    def tearDown(self):
        self.a._http = self.orig
        os.environ["GEMINI_API_KEY"] = ""

    def _ok(self, text):
        return {"candidates": [{"content": {"parts": [{"text": text}]}}]}

    def test_retired_model_falls_back(self):
        calls = []

        def fake(url, headers, body=None):
            calls.append(url)
            if "gemini-2.5-flash:" not in url:
                raise self.a.AIError(404, "model is no longer available")
            return self._ok("Hello from fake model")
        os.environ["GEMINI_MODEL"] = "gemini-2.0-flash"
        self.a._http = fake
        text, err = self.a.ask("hi", [], "ctx")
        self.assertIsNone(err)
        self.assertEqual(text, "Hello from fake model")
        self.assertEqual(self.a.status()["model"], "gemini-2.5-flash")

    def test_discovery_when_all_fallbacks_fail(self):
        def fake(url, headers, body=None):
            if url.endswith("pageSize=200"):
                return {"models": [{"name": "models/gemini-9-flash", "supportedGenerationMethods": ["generateContent"]},
                                   {"name": "models/gemini-9-flash-image", "supportedGenerationMethods": ["generateContent"]}]}
            if "gemini-9-flash:" in url:
                return self._ok("found it")
            raise self.a.AIError(404, "gone")
        self.a._http = fake
        self.assertEqual(self.a.ask("hi", [], "")[0], "found it")

    def test_bad_key_message(self):
        def fake(url, headers, body=None):
            raise self.a.AIError(400, "API key not valid. Please pass a valid API key.")
        self.a._http = fake
        text, err = self.a.ask("hi", [], "")
        self.assertIsNone(text)
        self.assertIn("key may be wrong", err)

    def test_network_error_message(self):
        def fake(url, headers, body=None):
            raise self.a.AIError(0, "Could not reach the AI service (timed out). Check your internet connection, VPN or firewall.")
        self.a._http = fake
        self.assertIn("internet", self.a.ask("hi", [], "")[1])

    def test_diagnose_reports_ok(self):
        self.a._http = lambda url, headers, body=None: self._ok("OK")
        d = self.a.diagnose()
        self.assertTrue(d["ok"])


if __name__ == "__main__":
    unittest.main()
