"""Check the AI connection from the terminal:  python scripts/test_ai.py   (prints the exact problem, never the key)"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app.config import load_env
load_env(os.path.join(os.path.dirname(__file__), "..", ".env"))
from app import assistant

r = assistant.diagnose()
for s in r["steps"]:
    print(("OK   " if s["ok"] else "FAIL ") + s["step"] + ": " + s["detail"])
print("\nRESULT:", "AI assistant works." if r["ok"] else "Problem: " + str(r["error"]))
