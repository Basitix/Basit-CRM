"""Google Gemini (official REST API). The model name comes from settings/env; none is assumed."""
import json
import os
import re

import requests


class GeminiError(Exception):
    """kind: not_configured | auth | quota | model_unavailable | temporary | blocked | invalid_response"""

    def __init__(self, kind, message):
        super().__init__(message)
        self.kind, self.message = kind, message

    @property
    def retryable(self):
        return self.kind == "temporary"


def config(model=None):
    from ..secrets_store import resolve  # a key saved in the app wins over the environment variable
    return {"key": resolve("gemini_api_key", "GEMINI_API_KEY"), "model": model or os.environ.get("GEMINI_MODEL", "")}


def _request(method, url, **kw):  # patched in tests
    return requests.request(method, url, timeout=(5, 45), **kw)


def _clean_model_name(model):
    m = str(model or "").strip()
    return m[7:] if m.startswith("models/") else m


def discover_models(api_key):
    """Return generateContent-capable Gemini text models available for this API key, best first."""
    if not api_key:
        return []
    try:
        resp = _request(
            "GET",
            "https://generativelanguage.googleapis.com/v1beta/models?pageSize=100",
            headers={"x-goog-api-key": api_key},
        )
        if resp.status_code >= 400:
            return []
        models = resp.json().get("models") or []
    except Exception:
        return []

    excluded = ("embedding", "imagen", "veo", "tts", "audio", "aqa", "whisper", "vision", "computer-use", "robotics", "thinking")
    available = []
    for item in models:
        methods = item.get("supportedGenerationMethods") or []
        if "generateContent" not in methods:
            continue
        name = _clean_model_name(item.get("name"))
        low = name.lower()
        if not low.startswith("gemini") or any(x in low for x in excluded):
            continue
        available.append(name)

    preferred_order = [
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
        "gemini-flash-lite-latest",
        "gemini-2.5-flash-lite",
        "gemini-3.5-flash",
        "gemini-3.8-flash",
        "gemini-flash-latest",
        "gemini-2.0-flash",
        "gemini-2.5-flash",
        "gemini-1.5-flash",
        "gemini-pro-latest",
    ]
    rank = {m: i for i, m in enumerate(preferred_order)}
    return sorted(available, key=lambda m: (rank.get(m, 999), "flash-lite" not in m, "flash" not in m, m))


def generate_json(cfg, system, user_text):
    model_name = _clean_model_name(cfg.get("model"))
    if not cfg.get("key") or not model_name:
        raise GeminiError("not_configured", "Set GEMINI_API_KEY and choose a model.")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
    body = {"systemInstruction": {"parts": [{"text": system}]}, "contents": [{"role": "user", "parts": [{"text": user_text}]}],
            "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"}}
    try:
        resp = _request("POST", url, headers={"x-goog-api-key": cfg["key"], "Content-Type": "application/json"}, json=body)
    except requests.RequestException as e:
        raise GeminiError("temporary", f"Network error: {e.__class__.__name__}")
    if resp.status_code >= 400:
        try:
            msg = (resp.json().get("error") or {}).get("message", "")
        except ValueError:
            msg = ""
        s = resp.status_code
        kind = ("quota" if s == 429 else "model_unavailable" if s == 404 or "no longer available" in msg.lower() else "auth" if s in (401, 403) or "API key" in msg
                else "temporary" if s >= 500 else "invalid_response")
        raise GeminiError(kind, msg or f"HTTP {s}")
    try:
        data = resp.json()
    except ValueError:
        raise GeminiError("invalid_response", "The response was not JSON.")
    if (data.get("promptFeedback") or {}).get("blockReason"):
        raise GeminiError("blocked", "The request was blocked by the provider.")
    try:
        parts = data["candidates"][0]["content"]["parts"]
        non_thought = [p.get("text", "") for p in parts if not p.get("thought")]
        text = "".join(non_thought) if any(non_thought) else "".join(p.get("text", "") for p in parts)
    except (KeyError, IndexError, TypeError):
        raise GeminiError("invalid_response", "The response had no content.")
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    try:
        return json.loads(text)
    except ValueError:
        raise GeminiError("invalid_response", "The model did not return valid JSON.")


def generate_with_tools(cfg, system, user_text, tools, *, tool_mode="AUTO", temperature=0.2):
    """Call Gemini with structured Function/Tool Calling support.

    Returns a dict:
        {
            "function_calls": [{"name": str, "args": dict}, ...],
            "text": str,
        }
    """
    model_name = _clean_model_name(cfg.get("model"))
    if not cfg.get("key") or not model_name:
        raise GeminiError("not_configured", "Set GEMINI_API_KEY and choose a model.")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
    body = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": user_text}]}],
        "generationConfig": {"temperature": temperature},
    }
    if tools:
        body["tools"] = [{"functionDeclarations": tools}]
        body["toolConfig"] = {"functionCallingConfig": {"mode": tool_mode}}
    try:
        resp = _request(
            "POST",
            url,
            headers={"x-goog-api-key": cfg["key"], "Content-Type": "application/json"},
            json=body,
        )
    except requests.RequestException as e:
        raise GeminiError("temporary", f"Network error: {e.__class__.__name__}")
    if resp.status_code >= 400:
        try:
            msg = (resp.json().get("error") or {}).get("message", "")
        except ValueError:
            msg = ""
        s = resp.status_code
        kind = (
            "quota"
            if s == 429
            else "model_unavailable"
            if s == 404 or "no longer available" in msg.lower()
            else "auth"
            if s in (401, 403) or "API key" in msg
            else "temporary"
            if s >= 500
            else "invalid_response"
        )
        raise GeminiError(kind, msg or f"HTTP {s}")
    try:
        data = resp.json()
    except ValueError:
        raise GeminiError("invalid_response", "The response was not JSON.")
    if (data.get("promptFeedback") or {}).get("blockReason"):
        raise GeminiError("blocked", "The request was blocked by the provider.")
    try:
        parts = data["candidates"][0]["content"]["parts"]
    except (KeyError, IndexError, TypeError):
        raise GeminiError("invalid_response", "The response had no content.")

    function_calls = []
    text_chunks = []
    for p in parts:
        if p.get("thought"):
            continue
        fc = p.get("functionCall")
        if fc and isinstance(fc, dict) and fc.get("name"):
            function_calls.append({
                "name": str(fc["name"]),
                "args": fc.get("args") if isinstance(fc.get("args"), dict) else {},
            })
        elif isinstance(p.get("text"), str) and p["text"]:
            text_chunks.append(p["text"])

    return {
        "function_calls": function_calls,
        "text": "".join(text_chunks).strip(),
    }


def generate_text(cfg, system, user_text, *, temperature=0.35):
    """Call Gemini to generate a concise natural-language reply (no forced JSON)."""
    res = generate_with_tools(cfg, system, user_text, tools=None, temperature=temperature)
    return res.get("text", "")


def check_key(cfg):
    """Cheap read-only call that proves the key is accepted. Raises GeminiError otherwise."""
    if not cfg["key"]:
        raise GeminiError("not_configured", "No API key saved.")
    try:
        resp = _request("GET", "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1", headers={"x-goog-api-key": cfg["key"]})
    except requests.RequestException as e:
        raise GeminiError("temporary", f"Network error: {e.__class__.__name__}")
    if resp.status_code >= 400:
        s = resp.status_code
        raise GeminiError("quota" if s == 429 else "auth" if s in (400, 401, 403) else "temporary", f"Google rejected the request (HTTP {s}).")
    return True
