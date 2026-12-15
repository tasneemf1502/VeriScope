#!/usr/bin/env bash
python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
echo; echo "Setup finished. Run:  python run.py"

if ! command -v ffmpeg >/dev/null; then echo "NOTE: install ffmpeg for video/audio (mac: brew install ffmpeg, ubuntu: sudo apt install ffmpeg). Photos work without it."; fi
