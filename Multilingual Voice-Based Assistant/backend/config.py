import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)
DB_PATH = DATA_DIR / "assistant.db"
UPLOAD_DIR = DATA_DIR / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)

SUPPORTED_LANGUAGES = {
    "en": {"name": "English", "speech": "en-US", "names": ["english", "eng", "en"]},
    "hi": {"name": "Hindi", "speech": "hi-IN", "names": ["hindi", "हिन्दी", "हिंदी", "hi"]},
    "ta": {"name": "Tamil", "speech": "ta-IN", "names": ["tamil", "தமிழ்", "ta"]},
    "te": {"name": "Telugu", "speech": "te-IN", "names": ["telugu", "తెలుగు", "te"]},
    "ur": {"name": "Urdu", "speech": "ur-PK", "names": ["urdu", "اردو", "ur"]},
    "bn": {"name": "Bengali", "speech": "bn-IN", "names": ["bengali", "বাংলা", "bn"]},
}

# LLM: defaults to local Ollama (free, unlimited). Override with any
# OpenAI-compatible endpoint via env vars.
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "http://localhost:11434/v1")
LLM_MODEL = os.getenv("LLM_MODEL", "qwen2.5:3b-instruct")  # fast on CPU; set qwen2.5:7b-instruct for higher quality
LLM_API_KEY = os.getenv("LLM_API_KEY", "ollama")  # Ollama ignores the value
TRANSLATE_PROVIDER = os.getenv("TRANSLATE_PROVIDER", "llm")  # llm | mymemory
MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", str(10 * 1024 * 1024)))
ALLOWED_UPLOAD_EXT = {".pdf", ".txt"}
RATE_LIMIT_PER_MIN = int(os.getenv("RATE_LIMIT_PER_MIN", "60"))
