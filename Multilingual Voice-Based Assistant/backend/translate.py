"""Translation provider.

Primary: MyMemory free API (no key). Fallback: the LLM itself, which is
surprisingly good at translation and supports all our languages.
"""
import requests
from . import llm
from .config import TRANSLATE_PROVIDER

_LANG_MAP = {
    "en": "en-US", "hi": "hi-IN", "ta": "ta-IN", "te": "te-IN", "ur": "ur-PK", "bn": "bn-IN",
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
        translated = data.get("responseData", {}).get("translatedText")
        if data.get("responseStatus") == 200 and translated:
            # MyMemory embeds quota/error notices inside translatedText
            bad = ("QUERY LENGTH LIMIT", "MYMEMORY WARNING", "INVALID", "QUERY LENGTH")
            if any(b in translated.upper() for b in bad):
                return None
            # reject garbage like "????-tools"
            if translated.count("?") > max(2, len(translated) * 0.3):
                return None
            return translated
    except Exception:
        pass
    return None


def _llm_translate(text: str, source: str, target: str) -> str | None:
    lang_names = {"en": "English", "hi": "Hindi", "ta": "Tamil", "te": "Telugu", "ur": "Urdu", "bn": "Bengali"}
    src = lang_names.get(source, source)
    tgt = lang_names.get(target, target)
    for attempt in range(2):
        try:
            out = llm.ask(
                f"Translate the following text from {src} to {tgt}. "
                f"Preserve meaning exactly; do not summarize or add information. "
                f"Output ONLY the translation in {tgt} script, no quotes or explanation.\n\n{text}",
                system="You are a professional translator. Output only the translated text.",
            )
            out = out.strip().strip('"')
            if out:
                return out
        except Exception:
            if attempt == 1:
                return None
    return None


def translate(text: str, source: str, target: str) -> dict:
    """Returns {translated_text, engine, confidence}."""
    if not text or not text.strip():
        return {"translated_text": "", "engine": "none", "confidence": 0.0}
    if source == target:
        return {"translated_text": text, "engine": "identity", "confidence": 1.0}

    # Indic-script pairs (ta/te) are noticeably better with the dedicated MT
    # engine; hi/en pairs are better with the LLM. Try the stronger engine first.
    indic_pair = "ta" in (source, target) or "te" in (source, target)
    providers = ["mymemory", "llm"] if (indic_pair or TRANSLATE_PROVIDER == "mymemory") else ["llm", "mymemory"]

    for provider in providers:
        result = _mymemory(text, source, target) if provider == "mymemory" else _llm_translate(text, source, target)
        if result:
            conf = 0.8 if provider == "mymemory" else 0.75
            return {"translated_text": result, "engine": provider, "confidence": conf}

    raise RuntimeError("All translation providers failed")
