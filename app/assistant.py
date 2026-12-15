"""AI Forensic Assistant. The API key is read from the server environment (.env) and never reaches the browser.
Gemini model names change often (gemini-2.0-flash was shut down on 2026-06-01), so the model is chosen like this:
cached working model -> GEMINI_MODEL from .env -> built-in fallbacks -> live ListModels discovery."""
import json
import os
import re
import urllib.error
import urllib.request

SYSTEM = """You are the VeriScope AI Forensic Assistant inside a digital content forensics tool.
Rules you must follow:
- Use ONLY the analysis data provided in the CONTEXT block. If no file is selected or a fact is not in the context, say so. Never invent scores, results, URLs, file histories or origins.
- Never state that an image is definitely authentic or definitely fake. Scores and detections are signals, not proof. Separate "detected signals" from "verified conclusions".
- Explain in simple English, short sentences, no jargon (or explain any jargon). Be concise (under 180 words unless asked for more). Use short bullet points when helpful.
- Suggest practical next investigation steps (find the original file, reverse image search, ask the source, compare copies).
- If asked something unrelated to digital content forensics, politely steer back."""
ORIGIN = "\nYou are acting as the AI Origin Investigator. Explain provenance clues, contradictions and gaps. You may suggest where to look for origin evidence, but you must not invent source URLs or claim a verified origin."

GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
FALLBACK_MODELS = ["gemini-2.5-flash", "gemini-3.6-flash", "gemini-3.7-flash", "gemini-2.5-flash-lite", "gemini-3.5-flash-lite"]
SKIP = ("image", "tts", "live", "audio", "embed", "thinking", "exp", "transcribe", "robotics", "computer", "native")
_cache = {}


def _provider():
    p = os.environ.get("AI_PROVIDER", "").lower()
    if p in ("gemini", "openai"):
        return p
    return "openai" if os.environ.get("OPENAI_API_KEY") else "gemini"


def _key(p):
    return os.environ.get("OPENAI_API_KEY" if p == "openai" else "GEMINI_API_KEY", "").strip()


def status():
    p = _provider()
    model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini") if p == "openai" else (_cache.get("model") or os.environ.get("GEMINI_MODEL") or FALLBACK_MODELS[0])
    return {"provider": p, "model": model, "configured": bool(_key(p)) and "your-key" not in _key(p)}


class AIError(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code, self.msg = code, msg


def _http(url, headers, body=None):
    req = urllib.request.Request(url, json.dumps(body).encode() if body is not None else None,
                                 {"Content-Type": "application/json", **headers}, method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=45) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            d = json.loads(e.read()).get("error", {})
            detail = d.get("message", "") if isinstance(d, dict) else str(d)
        except Exception:
            detail = ""
        raise AIError(e.code, detail[:300] or e.reason) from None
    except urllib.error.URLError as e:
        reason = str(e.reason)
        hint = (" Python could not verify the HTTPS certificate. On macOS run 'Install Certificates.command' from your Python folder; "
                "on Windows check antivirus/VPN/proxy HTTPS scanning.") if "CERTIFICATE" in reason.upper() else " Check your internet connection, VPN or firewall."
        raise AIError(0, f"Could not reach the AI service ({reason}).{hint}") from None
    except TimeoutError:
        raise AIError(0, "The AI service took too long to answer. Try again.") from None


def _friendly(e):
    m = f"{e.msg}" if e.code == 0 else f"HTTP {e.code}: {e.msg}"
    if e.code in (400, 401, 403) and "model" not in e.msg.lower():
        m += " | The key may be wrong, expired, restricted, or for a different provider. Check AI_PROVIDER and the key in .env."
    if e.code == 429:
        m += " | Quota or rate limit reached. Wait a minute, or use another model/key."
    return m


def _discover(key):
    d = _http(GEMINI_BASE + "?pageSize=200", {"x-goog-api-key": key})
    names = [m["name"].split("/")[-1] for m in d.get("models", [])
             if "generateContent" in m.get("supportedGenerationMethods", []) and "flash" in m["name"] and not any(s in m["name"] for s in SKIP)]
    ver = lambda n: float((re.search(r"gemini-(\d+(?:\.\d+)?)", n) or [0, 0])[1])
    return sorted(names, key=lambda n: (-ver(n), "lite" in n, n))


def _gemini(system, hist, message):
    key, tried, last = _key("gemini"), set(), None
    contents = [{"role": "model" if h["role"] == "assistant" else "user", "parts": [{"text": h["text"]}]} for h in hist]
    contents.append({"role": "user", "parts": [{"text": message}]})
    body = {"system_instruction": {"parts": [{"text": system}]}, "contents": contents, "generationConfig": {"temperature": 0.3, "maxOutputTokens": 800}}

    def attempt(models):
        nonlocal last
        for model in models:
            if model in tried:
                continue
            tried.add(model)
            try:
                d = _http(f"{GEMINI_BASE}/{model}:generateContent", {"x-goog-api-key": key}, body)
                parts = d["candidates"][0]["content"]["parts"]
                _cache["model"] = model
                return "".join(p.get("text", "") for p in parts).strip()
            except AIError as e:
                last = e
                if e.code not in (404, 429, 500, 503):   # key/permission/network errors will not be fixed by another model
                    raise
            except (KeyError, IndexError):
                last = AIError(200, "The AI service returned an empty answer (the request may have been blocked). Try rephrasing.")
        return None

    text = attempt([m for m in [_cache.get("model"), os.environ.get("GEMINI_MODEL"), *FALLBACK_MODELS] if m])
    if text is None:
        try:
            text = attempt(_discover(key))
        except AIError as e:
            last = last or e
    if text is None:
        raise last or AIError(0, "No Gemini model answered.")
    return text


def ask(message, history, context, mode="forensic"):
    s = status()
    if not s["configured"]:
        return None, "The AI assistant is not configured. Add your key to the .env file and restart the app."
    system = SYSTEM + (ORIGIN if mode == "origin" else "") + "\n\nCONTEXT (real analysis data from VeriScope):\n" + (context or "No file is selected.")
    hist = [h for h in (history or [])[-8:] if h.get("role") in ("user", "assistant") and h.get("text")]
    try:
        if s["provider"] == "openai":
            msgs = [{"role": "system", "content": system}] + [{"role": h["role"], "content": h["text"]} for h in hist] + [{"role": "user", "content": message}]
            d = _http("https://api.openai.com/v1/chat/completions", {"Authorization": "Bearer " + _key("openai")},
                      {"model": s["model"], "messages": msgs, "temperature": 0.3, "max_tokens": 700})
            return d["choices"][0]["message"]["content"].strip(), None
        return _gemini(system, hist, message), None
    except AIError as e:
        return None, _friendly(e)
    except (KeyError, IndexError):
        return None, "The AI service returned an unexpected answer. Try rephrasing."


def diagnose():
    """Step-by-step connection check used by Settings > Test AI connection and scripts/test_ai.py."""
    s, steps = status(), []
    steps.append({"step": "Key found in .env", "ok": s["configured"], "detail": f"provider = {s['provider']}"})
    if not s["configured"]:
        return {"ok": False, "steps": steps, "error": "Add your key to .env and restart the app."}
    text, err = ask("Reply with exactly: OK", [], "", "forensic")
    steps.append({"step": "Ask the AI a test question", "ok": err is None, "detail": err or f"model {status()['model']} replied: {text[:80]}"})
    return {"ok": err is None, "steps": steps, "model": status()["model"], "error": err}
