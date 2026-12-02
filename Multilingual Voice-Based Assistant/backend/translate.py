"""Translation provider.

Primary: MyMemory free API (no key). Fallback: the LLM itself, which is
surprisingly good at translation and supports all our languages.
"""
import requests
from . import llm
from .config import TRANSLATE_PROVIDER

_LANG_MAP = {
    "en": "en-US", "hi": "hi-IN", "ta": "ta-IN", "te": "te-IN",
    "hinglish": "hi-IN",
}
_TIMEOUT = 20


def _mymemory(text: str, source: str, target: str) -> str | None:
    try:
        resp = requests.get(
            "https://api.mymemory.translated.net/get",
            params={"q": text[:450], "langpair": f"{_LANG_MAP.get(source, source)}|{_LANG_MAP.get(target, target)}"},
            timeout=_TIMEOUT,
        )
        data = resp.json()
        if data.get("responseStatus") == 200 and data.get("responseData", {}).get("translatedText"):
            return data["responseData"]["translatedText"]
    except Exception:
        pass
    return None


def _llm_translate(text: str, source: str, target: str) -> str | None:
    lang_names = {"en": "English", "hi": "Hindi", "ta": "Tamil", "te": "Telugu"}
    src = lang_names.get(source, source)
    tgt = lang_names.get(target, target)
    try:
        out = llm.ask(
            f"Translate the following text from {src} to {tgt}. "
            f"Preserve meaning exactly; do not summarize or add information. "
            f"Output ONLY the translation, no quotes or explanation.\n\n{text}",
            system="You are a professional translator. Output only the translated text.",
        )
        out = out.strip().strip('"')
        return out or None
    except Exception:
        return None


def translate(text: str, source: str, target: str) -> dict:
    """Returns {translated_text, engine, confidence}."""
    if not text or not text.strip():
        return {"translated_text": "", "engine": "none", "confidence": 0.0}
    if source == target:
        return {"translated_text": text, "engine": "identity", "confidence": 1.0}

    if TRANSLATE_PROVIDER == "mymemory":
        result = _mymemory(text, source, target)
        if result:
            return {"translated_text": result, "engine": "mymemory", "confidence": 0.8}
        # fallback to LLM
        result = _llm_translate(text, source, target)
        if result:
            return {"translated_text": result, "engine": "llm", "confidence": 0.75}
    else:
        result = _llm_translate(text, source, target)
        if result:
            return {"translated_text": result, "engine": "llm", "confidence": 0.75}
        result = _mymemory(text, source, target)
        if result:
            return {"translated_text": result, "engine": "mymemory", "confidence": 0.8}

    raise RuntimeError("All translation providers failed")
