"""Document upload + text extraction + chunking."""
import re
from pathlib import Path

from pypdf import PdfReader

from .config import ALLOWED_UPLOAD_EXT, MAX_UPLOAD_BYTES, UPLOAD_DIR
from . import db

MAX_CHUNK_CHARS = 1200


def validate_upload(filename: str, size: int) -> str | None:
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_UPLOAD_EXT:
        return f"Unsupported file type '{ext}'. Allowed: {', '.join(ALLOWED_UPLOAD_EXT)}"
    if size > MAX_UPLOAD_BYTES:
        return f"File too large (max {MAX_UPLOAD_BYTES // (1024*1024)} MB)"
    return None


def extract_text(path: Path) -> tuple[str, int | None]:
    """Returns (full_text, page_count or None)."""
    ext = path.suffix.lower()
    if ext == ".txt":
        return path.read_text(encoding="utf-8", errors="replace"), None
    if ext == ".pdf":
        reader = PdfReader(str(path))
        pages = len(reader.pages)
        parts = []
        for i, page in enumerate(reader.pages):
            try:
                t = page.extract_text() or ""
            except Exception:
                t = ""
            if t.strip():
                parts.append(f"[[PAGE {i+1}]]\n{t}")
        return "\n\n".join(parts), pages
    raise ValueError("Unsupported file type")


def chunk_text(text: str) -> list[tuple[int | None, int, str]]:
    """Split into ~1200-char chunks, preserving [[PAGE n]] markers."""
    # Split on page markers, keep track
    segments = re.split(r"(\[\[PAGE \d+\]\]\n?)", text)
    chunks = []
    current_page = None
    buf = ""
    idx = 0
    for seg in segments:
        m = re.match(r"\[\[PAGE (\d+)\]\]", seg)
        if m:
            if buf.strip():
                chunks.append((current_page, idx, buf.strip()))
                idx += 1
                buf = ""
            current_page = int(m.group(1))
            continue
        buf += seg
        while len(buf) > MAX_CHUNK_CHARS:
            cut = buf.rfind("\n", 0, MAX_CHUNK_CHARS)
            if cut < MAX_CHUNK_CHARS // 2:
                cut = MAX_CHUNK_CHARS
            chunks.append((current_page, idx, buf[:cut].strip()))
            idx += 1
            buf = buf[cut:]
    if buf.strip():
        chunks.append((current_page, idx, buf.strip()))
    return chunks


def ingest_upload(filename: str, data: bytes) -> dict:
    """Validate, store, extract, chunk. Returns document dict."""
    err = validate_upload(filename, len(data))
    if err:
        raise ValueError(err)
    safe_name = re.sub(r"[^\w.\-]", "_", filename)
    path = UPLOAD_DIR / f"{db.now_iso().replace(':','-')}_{safe_name}"
    path.write_bytes(data)
    text, pages = extract_text(path)
    if not text.strip():
        path.unlink(missing_ok=True)
        raise ValueError("No readable text found in document")
    doc = db.add_document(filename, str(path), pages)
    db.add_chunks(doc["id"], chunk_text(text))
    return {**doc, "char_count": len(text)}


def get_context(document_id: int, question: str, max_chars: int = 7000) -> tuple[str, list[dict]]:
    """Retrieve relevant chunks (simple keyword scoring) + all chunks metadata."""
    chunks = db.search_chunks(document_id)
    if not chunks:
        return "", chunks
    qwords = set(re.findall(r"\w+", question.lower())) - {"the", "a", "is", "what", "in", "of", "to", "and"}
    scored = []
    for ch in chunks:
        text_l = ch["text"].lower()
        score = sum(1 for w in qwords if w in text_l)
        scored.append((score, ch))
    scored.sort(key=lambda x: -x[0])
    out, total = [], 0
    for score, ch in scored[:6]:
        if total + len(ch["text"]) > max_chars and out:
            break
        out.append(ch)
        total += len(ch["text"])
    context = "\n\n".join(
        (f"[Page {ch['page']}]\n" if ch["page"] is not None else "") + ch["text"] for ch in out
    )
    return context, chunks
