@echo off
python -m venv .venv
call .venv\Scripts\activate
pip install -r requirements.txt
echo.
echo Setup finished. Run:  python run.py

where ffmpeg >nul 2>nul || echo NOTE: video and audio need ffmpeg. Install with:  winget install Gyan.FFmpeg   (photos work without it)
