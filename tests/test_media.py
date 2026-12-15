"""Video / audio / link tests. They use the generated demo files in samples/ (run scripts/make_media_samples.py first)."""
import os
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["GEMINI_API_KEY"] = ""
from app import create_app
from app.media import analyze_audio, analyze_video, ff, fetch

SAMPLES = os.path.join(os.path.dirname(__file__), "..", "samples")
NEED = ["clean_video.mp4", "spliced_streamcopy.mp4", "spliced_reencoded.mp4", "frozen_patch.mp4", "clean_audio.wav", "spliced_audio.wav"]


def setUpModule():
    if not ff.available():
        raise unittest.SkipTest("ffmpeg not installed")
    if not all(os.path.exists(os.path.join(SAMPLES, n)) for n in NEED):
        subprocess.check_call([sys.executable, os.path.join(os.path.dirname(__file__), "..", "scripts", "make_media_samples.py")])


def vid(name):
    return analyze_video(os.path.join(SAMPLES, name), name, lambda *_: None)[0]


def aud(name):
    return analyze_audio(os.path.join(SAMPLES, name), name, lambda *_: None)[0]


def near(r, t, tol=0.6, kinds=("edit",)):
    return [p for p in r["edit_points"] if p["kind"] in kinds and abs(p["t"] - t) <= tol]


class VideoTests(unittest.TestCase):
    def test_clean_video_is_not_flagged(self):
        r = vid("clean_video.mp4")
        self.assertLess(r["score"], 30)
        self.assertEqual([p for p in r["edit_points"] if p["kind"] == "edit"], [])

    def test_stream_copy_join_found_at_6s(self):
        r = vid("spliced_streamcopy.mp4")
        self.assertGreaterEqual(r["score"], 50)
        hit = near(r, 6.0)
        self.assertTrue(hit and hit[0]["agree"] >= 2)

    def test_reencoded_cut_found_at_6s(self):
        r = vid("spliced_reencoded.mp4")
        self.assertGreaterEqual(r["score"], 45)
        self.assertTrue(near(r, 6.0))

    def test_freeze_found_at_3s(self):
        r = vid("frozen_patch.mp4")
        self.assertGreaterEqual(r["score"], 50)
        self.assertTrue(near(r, 3.0, 0.4))

    def test_every_video_has_all_checks(self):
        r = vid("clean_video.mp4")
        self.assertGreaterEqual(len(r["engines"]), 16)
        self.assertTrue(all(0 <= e["score"] <= 100 for e in r["engines"]))


class AudioTests(unittest.TestCase):
    def test_clean_audio(self):
        r = aud("clean_audio.wav")
        self.assertLess(r["score"], 30)
        self.assertEqual([p for p in r["edit_points"] if p["kind"] == "edit"], [])

    def test_spliced_audio_points(self):
        r = aud("spliced_audio.wav")
        self.assertGreaterEqual(r["score"], 50)
        self.assertTrue(near(r, 12.0, 0.8), "pasted section start")
        self.assertTrue(near(r, 20.0, 0.8), "pasted section end")
        self.assertTrue(near(r, 8.5, 0.5), "inserted silence")
        self.assertTrue(near(r, 5.1, 0.8) or near(r, 24.1, 0.8), "copy-paste")


class LinkTests(unittest.TestCase):
    def test_private_addresses_are_refused(self):
        os.environ.pop("ALLOW_PRIVATE_URLS", None)
        for u in ("http://127.0.0.1/x.mp4", "http://169.254.169.254/latest/meta-data", "http://localhost:8080/a.jpg", "http://10.0.0.5/a.mp3"):
            with self.assertRaises(fetch.LinkError, msg=u):
                fetch.fetch_direct(u, tempfile.mkdtemp(), 1 << 20)

    def test_platform_detection(self):
        self.assertEqual(fetch.platform_of("https://www.youtube.com/watch?v=x"), "YouTube")
        self.assertEqual(fetch.platform_of("https://youtu.be/x"), "YouTube")
        self.assertEqual(fetch.platform_of("https://www.instagram.com/reel/abc/"), "Instagram")
        self.assertIsNone(fetch.platform_of("https://example.com/a.mp4"))
        self.assertIsNone(fetch.platform_of("https://notyoutube.com/a"))

    def test_api_link_job_reports_error(self):
        c = create_app(tempfile.mkdtemp()).test_client()
        r = c.post("/api/analyze", data={"url": "http://127.0.0.1:9/a.mp4"}, content_type="multipart/form-data")
        for _ in range(100):
            j = c.get("/api/jobs/" + r.json["job"]).json
            if j["state"] != "running" and j["state"] != "queued":
                break
            time.sleep(0.1)
        self.assertEqual(j["state"], "error")
        self.assertIn("private", j["error"])


if __name__ == "__main__":
    unittest.main()
