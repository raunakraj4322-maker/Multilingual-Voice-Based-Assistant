"""LLM provider abstraction.

Default: Pollinations.ai (free, no key). Can be pointed at any
OpenAI-compatible chat completions endpoint via env vars:
  LLM_BASE_URL, LLM_MODEL, LLM_API_KEY
"""
import json
import re
import requests
from .config import LLM_BASE_URL, LLM_MODEL, LLM_API_KEY

_TIMEOUT = 120

SYSTEM_PROMPT = (
    "You are a helpful multilingual voice assistant. Users may speak English, Hindi, "
    "Tamil, Telugu, Urdu, Bengali, or Hinglish (Hindi-English mix). Always reply in the same language "
    "the user used, unless asked otherwise. Be concise and conversational — keep answers "
    "under ~120 words since replies are spoken aloud. If the user "
    "asks you to translate, output ONLY the translated text. If asked to correct "
    "grammar, show the corrected sentence then a one-line explanation."
)


def _post_chat(messages: list[dict]) -> str:
    url = LLM_BASE_URL.rstrip("/")
    last_err = None
    # Free endpoint: try configured model, then common fallbacks.
    models = [LLM_MODEL]
    if "pollinations" in url:
        models += [m for m in ("openai", "mistral", "llama") if m != LLM_MODEL]
    attempts = models[:3] + [models[0]]  # one extra retry of the primary model
    for attempt, model in enumerate(attempts):
        try:
            if "openai" in url.lower() or LLM_API_KEY:
                # OpenAI-compatible endpoint
                headers = {"Content-Type": "application/json"}
                if LLM_API_KEY:
                    headers["Authorization"] = f"Bearer {LLM_API_KEY}"
                resp = requests.post(
                    url if url.endswith("/chat/completions") else url + "/chat/completions",
                    json={"model": model, "messages": messages, "temperature": 0.4,
                          "max_tokens": 320, "keep_alive": "30m"},
                    headers=headers,
                    timeout=_TIMEOUT,
                )
                resp.raise_for_status()
                return resp.json()["choices"][0]["message"]["content"]

            # Pollinations native format
            payload = {"messages": messages, "model": model, "private": True}
            resp = requests.post(url + "/", json=payload, timeout=_TIMEOUT)
            resp.raise_for_status()
            text = resp.text.strip()
            if text:
                return text
            raise RuntimeError("empty LLM response")
        except Exception as e:
            last_err = e
            if attempt == 0:
                continue
    raise last_err


def chat(messages: list[dict]) -> str:
    """messages: list of {role, content}. System prompt is prepended."""
    full = [{"role": "system", "content": SYSTEM_PROMPT}] + messages
    return _post_chat(full)


def ask(prompt: str, system: str | None = None, messages: list[dict] | None = None) -> str:
    msgs = [{"role": "system", "content": system or SYSTEM_PROMPT}]
    if messages:
        msgs += messages
    msgs.append({"role": "user", "content": prompt})
    return chat(msgs)


def complete_json(prompt: str, schema_hint: str = "") -> dict | None:
    """Ask the model for JSON only; returns parsed dict or None on failure."""
    sys = (
        "You are a strict JSON generator. Output ONLY valid JSON, no markdown, no "
        "explanation. " + schema_hint
    )
    try:
        out = ask(prompt, system=sys)
        out = re.sub(r"^```(?:json)?|```$", "", out.strip(), flags=re.MULTILINE).strip()
        m = re.search(r"\{.*\}", out, flags=re.DOTALL)
        if m:
            return json.loads(m.group(0))
    except Exception:
        return None
    return None


def healthcheck() -> bool:
    try:
        if LLM_API_KEY or "openai" in LLM_BASE_URL.lower():
            r = requests.post(
                LLM_BASE_URL.rstrip("/") + "/chat/completions",
                json={"model": LLM_MODEL, "messages": [{"role": "user", "content": "ping"}], "max_tokens": 5},
                headers={"Content-Type": "application/json",
                         **({"Authorization": f"Bearer {LLM_API_KEY}"} if LLM_API_KEY else {})},
                timeout=20,
            )
            return r.status_code == 200 and bool(r.json().get("choices"))
        r = requests.post(
            LLM_BASE_URL.rstrip("/") + "/",
            json={"messages": [{"role": "user", "content": "ping"}], "model": LLM_MODEL},
            timeout=20,
        )
        return r.status_code == 200 and bool(r.text.strip())
    except Exception:
        return False
