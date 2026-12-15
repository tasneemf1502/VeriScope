"""VeriScope launcher. Run:  python run.py   (installs missing packages automatically)."""
import importlib.util
import os
import socket
import subprocess
import sys
import threading
import webbrowser

ROOT = os.path.dirname(os.path.abspath(__file__))
os.chdir(ROOT)


def ensure_packages():
    if all(importlib.util.find_spec(m) for m in ("flask", "PIL", "numpy", "yt_dlp")):
        return
    print("Installing required packages from requirements.txt ...")
    subprocess.check_call([sys.executable, "-m", "pip", "install", "-r", os.path.join(ROOT, "requirements.txt")])


def port_busy(port):
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def pick_port(start=5000):
    """Never share a port with an older running copy (on Windows the old one would keep answering)."""
    for p in range(start, start + 20):
        if not port_busy(p):
            if p != start:
                print(f"\n  WARNING: port {start} is already used by another program (maybe an OLD VeriScope).\n"
                      f"  Using port {p} instead. Stop the old one with Ctrl+C in its terminal to avoid confusion.")
            return p
    raise SystemExit("No free port found between 5000 and 5019. Close other programs and try again.")


if __name__ == "__main__":
    ensure_packages()
    from app import create_app

    app = create_app()
    port = pick_port(5000)
    url = f"http://127.0.0.1:{port}"
    print(f"\n  VeriScope is running at {url}\n  Press Ctrl+C in this terminal to stop it.\n")
    threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    app.run(host="127.0.0.1", port=port, debug=False)
