# VeriScope: is it real? Let's check! ✨

Check **photos, videos, audio and YouTube / Instagram links** for edits, splices and AI. For video and audio it shows **exactly where** in the timeline something was cut, joined, frozen or pasted.

**Live demo:** [veriscope-7btn.onrender.com](https://veriscope-7btn.onrender.com)

| Type | Checks | What you get |
|---|---|---|
| 📸 Photo | 7 (metadata, file structure, ELA, noise, frequency, copy-move, synthetic) | verdict + heatmaps |
| 🎬 Video | 9 video checks + 6 on the soundtrack + 1 cross-check | verdict + **timeline of edit points** with thumbnails, click to jump and watch |
| 🎧 Audio | 8 checks + 1 cross-check | verdict + timeline + spectrogram, click to jump and listen |
| 🔗 Link | YouTube, Instagram, any direct file URL | downloaded safely, then analysed like a file |

The cross-check lines up timestamps from all checks: a moment flagged by several independent checks (e.g. encoder pattern change + noise change + hard cut at 6.02 s) is shown as strong evidence.

## Run it on your computer
1. Python 3.10+. Run `setup.bat` (Windows) or `./setup.sh` (Mac/Linux), then `python run.py`. Photos work immediately.
2. For **video and audio install ffmpeg** (`winget install Gyan.FFmpeg`, `brew install ffmpeg`, or `sudo apt install ffmpeg`). `static-ffmpeg` tries to fetch it automatically if it is missing.
3. Demo files: `python scripts/make_media_samples.py` writes a clean video, three edited videos and two audio files into `samples/`.
4. Tests: `python -m unittest discover -s tests -v`

## Deploy it
**Docker (any host):** `docker build -t veriscope . && docker run -p 8000:8000 -v veriscope-data:/data -e APP_PASSWORD=choose-one -e GEMINI_API_KEY=... veriscope`
**Render:** push to GitHub, New > Blueprint (`render.yaml` is included). Add the secrets in the dashboard.
Notes: keep **one worker** (jobs are tracked in memory; threads give concurrency). Set `APP_PASSWORD` on any public URL. Videos need RAM, so use a paid plan. Settings are in `.env.example`.

## AI buddy
Optional. Put `GEMINI_API_KEY` (or `OPENAI_API_KEY` with `AI_PROVIDER=openai`) in `.env` locally or as a host environment variable. It never reaches the browser. **Never commit or zip `.env`.**

## Honest limits (say these in your viva)
- Results are **leads for a human, not proof**. A clean score does not prove a file is real.
- The checks are classical forensics (statistics, container and timing analysis). There is **no deepfake / face-swap / cloned-voice model**; the "AI" checks mostly read markers (C2PA, tool names) plus weak heuristics. An optional ONNX model can be dropped in `models/deepfake.onnx` for images.
- **YouTube / Instagram re-encode every upload**, which erases many clues. VeriScope halves the weight of checks that depend on the original file when a file came from a link and says so on the result. Some posts need a login or block cloud servers; then upload the file instead (`YTDLP_COOKIES` can help).
- Only the first 300 s of a video/audio are analysed (configurable). Dissolves and fades are not detected as cuts. Cuts are normal in edited videos; they only matter for clips claimed to be one take.
- Tested on generated media with known edits (see `tests/test_media.py`), **not yet on a labelled set of real-world edited videos**. Expect false alarms and misses on real footage.

## Layout
```
run.py / wsgi.py            local launcher / gunicorn entry      Dockerfile, render.yaml
app/routes.py               REST API + background jobs (app/jobs.py, app/pipeline.py)
app/engines/                the 7 photo checks + score fusion
app/media/video.py          9 video checks      app/media/audio.py   8 audio checks
app/media/__init__.py       edit-point merging + corroboration       app/media/fetch.py  links (SSRF-safe, yt-dlp)
app/media/ff.py, mp4.py     ffmpeg wrappers, MP4 box reader
app/static/                 Cute pastel frontend with mascot "Scopy" (themes: Cutie Pie (default), Neon Night, Sunny Pop, Bubblegum, High Contrast), About page
docs/agile/                 GitHub Projects board setup + BACKLOG.csv       .github/  CI, issue + PR templates
```

## Team process
We use one agile tool: a **GitHub Projects Kanban board** (see `docs/agile/README.md`), issues from `BACKLOG.csv`, pull requests with a Definition of Done, and CI that runs the tests on every push.


## Accuracy: what changed in v4 and the honest limits

v3 over-flagged normal photos (a typical phone photo could come out "manipulated"). v4 re-calibrated every image check:

- Error-level and noise checks now compare *like with like* (same texture and brightness) instead of using whole-image statistics, and they discount heavily compressed files.
- "No EXIF", editor software tags, C2PA presence and Motion-Photo trailers are no longer treated as evidence of editing; only explicit AI-generation markers are decisive.
- Copy-move ignores repeating patterns (bricks, slats, fabric, windows) and small nearby repeats.
- Score fusion needs agreement: one noisy check can lift a file to "Inconclusive" at most. Strong, reliable findings (AI marker, a large cloned region, a video join/freeze) still reach "Likely Manipulated".

Measured with `scripts/calibrate_images.py` on real camera JPEGs (public ianare/exif-samples) re-saved as WhatsApp / half-size / no-EXIF copies, plus synthetic splice, clone and retouch edits: see the numbers printed by the script. Genuine photos are rarely flagged; **subtle edits are only partly detected**, so many land in "Inconclusive". Treat every score as a lead, not proof.
