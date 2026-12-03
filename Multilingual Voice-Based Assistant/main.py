"""Root entrypoint for deploy platforms (Render, Railway, etc.).

Exposes the FastAPI `app` from backend.main so auto-detection works.
Run locally with: uvicorn main:app --host 0.0.0.0 --port 8000
"""
from backend.main import app  # noqa: F401
