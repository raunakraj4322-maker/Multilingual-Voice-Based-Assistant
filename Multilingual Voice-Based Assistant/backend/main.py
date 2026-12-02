import subprocess
import time
import uuid
from collections import defaultdict, deque
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import assistant, db, documents, llm, translate, weather
from .config import (ALLOWED_UPLOAD_EXT, MAX_UPLOAD_BYTES, RATE_LIMIT_PER_MIN,
                     SUPPORTED_LANGUAGES)

app = FastAPI(title="Multilingual Voice Assistant API")

# Allow the Vite dev server in development; same-origin in production.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------- rate limiting (simple in-memory sliding window) ----------
_hits: dict[str, deque] = defaultdict(deque)


@app.middleware("http")
async def rate_limit_middleware(request: Request, call_next):
    if request.url.path.startswith("/api/"):
        key = request.client.host if request.client else "unknown"
        now = time.time()
        window = _hits[key]
        while window and now - window[0] > 60:
            window.popleft()
        if len(window) >= RATE_LIMIT_PER_MIN:
            return JSONResponsePlain({"detail": "Rate limit exceeded. Please slow down."})
        window.append(now)
    return await call_next(request)


def JSONResponsePlain(content):
    from fastapi.responses import JSONResponse
    return JSONResponse(content, status_code=429)


@app.on_event("startup")
def startup():
    db.init_db()


# ---------- schemas ----------
class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    session_id: str | None = None
    language: str | None = None  # manual override: en|hi|ta|te|hinglish
    mode: str = "assistant"  # assistant | learning


class TranslateIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    source: str = "auto"
    target: str


class WeatherIn(BaseModel):
    location: str | None = None
    lat: float | None = None
    lon: float | None = None


class ReminderIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    due_at: str
    recur: str | None = None


class ReminderPatch(BaseModel):
    title: str | None = None
    due_at: str | None = None
    recur: str | None = None
    done: bool | None = None


class TaskIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    priority: str = "medium"
    due_date: str | None = None


class TaskPatch(BaseModel):
    title: str | None = None
    priority: str | None = None
    due_date: str | None = None
    done: bool | None = None


class DocAskIn(BaseModel):
    document_id: int
    question: str = Field(min_length=1, max_length=2000)
    language: str | None = None


class SettingIn(BaseModel):
    key: str
    value: str


# ---------- meta ----------
@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "languages": list(SUPPORTED_LANGUAGES.keys()) + ["hinglish"],
        "llm_available": llm.healthcheck(),
    }


@app.get("/api/languages")
def languages():
    out = {k: {"name": v["name"], "speech": v["speech"]} for k, v in SUPPORTED_LANGUAGES.items()}
    out["hinglish"] = {"name": "Hinglish", "speech": "hi-IN"}
    return out


# ---------- chat / assistant ----------
@app.post("/api/chat")
def chat(body: ChatIn):
    sid = body.session_id or uuid.uuid4().hex[:16]
    try:
        result = assistant.process_message(sid, body.message, body.language)
    except Exception as e:
        result = {
            "reply": "Sorry, something went wrong while processing that. Please try again.",
            "intent": "error", "detected_language": body.language or "en",
            "confidence": 0.0, "needs_clarification": False,
            "clarification": None, "pending_action": None, "data": None,
        }
    result["session_id"] = sid
    try:
        db.add_message(sid, "user", body.message)
        db.add_message(sid, "assistant", result["reply"])
    except Exception:
        pass
    return result


@app.get("/api/history")
def chat_history(session_id: str, limit: int = 300):
    return {"messages": db.list_messages(session_id, min(limit, 500))}


@app.post("/api/chat/clear")
def chat_clear(body: dict):
    sid = body.get("session_id")
    if sid:
        assistant.clear_session(sid)
        db.clear_messages(sid)
    return {"cleared": True}


# ---------- open real desktop apps (local machine, whitelisted) ----------
_SYS_COMMANDS = {
    "camera": ["cmd", "/c", "start", "", r"shell:AppsFolder\Microsoft.WindowsCamera_8wekyb3d8bbwe!App"],
    "chrome": ["cmd", "/c", "start", "", "chrome"],
    "edge": ["cmd", "/c", "start", "", "microsoft-edge:"],
    "calculator": ["cmd", "/c", "start", "", "calc"],
    "notepad": ["cmd", "/c", "start", "", "notepad"],
    "files": ["explorer.exe"],
    "settings": ["cmd", "/c", "start", "", "ms-settings:"],
    "paint": ["cmd", "/c", "start", "", "mspaint"],
    "terminal": ["cmd", "/c", "start", "", "wt"],
    "whatsapp": ["cmd", "/c", "start", "", "whatsapp:"],
    "spotify": ["cmd", "/c", "start", "", "spotify:"],
    "downloads": ["explorer.exe", "shell:Downloads"],
    "documents": ["explorer.exe", "shell:Personal"],
    "desktop folder": ["explorer.exe", "shell:Desktop"],
    "pictures": ["explorer.exe", "shell:My Pictures"],
    "music folder": ["explorer.exe", "shell:My Music"],
    "videos": ["explorer.exe", "shell:My Video"],
}

# ---------- PC control actions (volume, media, power, screenshot…) ----------
_SS_PS = (
    "Add-Type -AssemblyName System.Windows.Forms,System.Drawing;"
    "$b=[System.Windows.Forms.SystemInformation]::VirtualScreen;"
    "$bmp=New-Object Drawing.Bitmap $b.Width,$b.Height;"
    "$g=[Drawing.Graphics]::FromImage($bmp);"
    "$g.CopyFromScreen($b.Left,$b.Top,0,0,$bmp.Size);"
    "$d=\"$env:USERPROFILE\\Pictures\\Screenshots\";"
    "New-Item -ItemType Directory -Force $d|Out-Null;"
    "$p=\"$d\\screen_$(Get-Date -f yyyyMMdd_HHmmss).png\";"
    "$bmp.Save($p);explorer $p"
)
_BRIGHT_PS = (
    "$m=Get-WmiObject -Namespace root/wmi -Class WmiMonitorBrightnessMethods;"
    "$c=(Get-WmiObject -Namespace root/wmi -Class WmiMonitorBrightness).CurrentBrightness;"
    "$m.WmiSetBrightness(1,[Math]::Min(100,[Math]::Max(0,$c{delta})))"
)

_PC_COMMANDS = {
    "volume_up": ["powershell", "-NoProfile", "-c", "(New-Object -ComObject WScript.Shell).SendKeys([char]175)"],
    "volume_down": ["powershell", "-NoProfile", "-c", "(New-Object -ComObject WScript.Shell).SendKeys([char]174)"],
    "mute": ["powershell", "-NoProfile", "-c", "(New-Object -ComObject WScript.Shell).SendKeys([char]173)"],
    "play_pause": ["powershell", "-NoProfile", "-c", "(New-Object -ComObject WScript.Shell).SendKeys([char]179)"],
    "next_track": ["powershell", "-NoProfile", "-c", "(New-Object -ComObject WScript.Shell).SendKeys([char]176)"],
    "previous_track": ["powershell", "-NoProfile", "-c", "(New-Object -ComObject WScript.Shell).SendKeys([char]177)"],
    "lock": ["rundll32.exe", "user32.dll,LockWorkStation"],
    "screenshot": ["powershell", "-NoProfile", "-c", _SS_PS],
    "brightness_up": ["powershell", "-NoProfile", "-c", _BRIGHT_PS.format(delta="+10")],
    "brightness_down": ["powershell", "-NoProfile", "-c", _BRIGHT_PS.format(delta="-10")],
    "shutdown": ["shutdown", "/s", "/t", "60"],
    "restart": ["shutdown", "/r", "/t", "60"],
    "sleep": ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"],
}


@app.post("/api/pc")
def pc_control(body: dict):
    action = str(body.get("action", "")).strip().lower()
    cmd = _PC_COMMANDS.get(action)
    if not cmd:
        raise HTTPException(404, f"Unknown action: {action}")
    try:
        subprocess.Popen(cmd, shell=False)
        return {"ok": True, "action": action}
    except Exception as e:
        raise HTTPException(500, f"Could not perform {action}: {e}")


_CLOSE_MAP = {
    "chrome": "chrome.exe", "google chrome": "chrome.exe",
    "edge": "msedge.exe", "microsoft edge": "msedge.exe",
    "notepad": "notepad.exe", "calculator": "calculatorapp.exe",
    "calc": "calculatorapp.exe", "spotify": "spotify.exe",
    "whatsapp": "whatsapp.exe", "paint": "mspaint.exe",
    "terminal": "wt.exe", "cmd": "cmd.exe",
}


@app.post("/api/close")
def close_app(body: dict):
    name = str(body.get("app", "")).strip().lower()
    proc = _CLOSE_MAP.get(name)
    if not proc:
        raise HTTPException(404, f"Unknown app: {name}")
    subprocess.Popen(["taskkill", "/IM", proc])
    return {"ok": True, "app": name}


@app.post("/api/open")
def open_app(body: dict):
    app_name = str(body.get("app", "")).strip().lower()
    cmd = _SYS_COMMANDS.get(app_name)
    if not cmd:
        raise HTTPException(404, f"Unknown app: {app_name}")
    try:
        subprocess.Popen(cmd, shell=False)
        return {"ok": True, "app": app_name}
    except Exception as e:
        raise HTTPException(500, f"Could not open {app_name}: {e}")


# ---------- translation (Bridge Mode backend) ----------
@app.post("/api/translate")
def do_translate(body: TranslateIn):
    source = body.source if body.source != "auto" else assistant.detect_language(body.text)
    try:
        return translate.translate(body.text, source, body.target)
    except Exception:
        raise HTTPException(502, "Translation service unavailable")


# ---------- weather ----------
@app.post("/api/weather")
def do_weather(body: WeatherIn):
    try:
        w = weather.get_weather(location=body.location, lat=body.lat, lon=body.lon)
        return w
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception:
        raise HTTPException(502, "Weather service unavailable")


@app.get("/api/weather/{location}")
def do_weather_get(location: str):
    return do_weather(WeatherIn(location=location))


# ---------- reminders ----------
@app.get("/api/reminders")
def get_reminders(all: bool = False):
    return {"reminders": db.list_reminders(include_done=all)}


@app.post("/api/reminders")
def create_reminder(body: ReminderIn):
    from datetime import datetime
    try:
        datetime.fromisoformat(body.due_at)
    except ValueError:
        raise HTTPException(400, "Invalid due_at datetime (ISO format required)")
    if body.recur and body.recur not in ("daily", "weekly"):
        raise HTTPException(400, "recur must be 'daily' or 'weekly'")
    return db.add_reminder(body.title, body.due_at, body.recur)


@app.patch("/api/reminders/{rid}")
def patch_reminder(rid: int, body: ReminderPatch):
    r = db.update_reminder(rid, **body.model_dump(exclude_none=True))
    if not r:
        raise HTTPException(404, "Reminder not found")
    return r


@app.delete("/api/reminders/{rid}")
def delete_reminder(rid: int):
    if not db.delete_reminder(rid):
        raise HTTPException(404, "Reminder not found")
    return {"deleted": rid}


# ---------- tasks / planner ----------
@app.get("/api/tasks")
def get_tasks(all: bool = False):
    return {"tasks": db.list_tasks(include_done=all)}


@app.post("/api/tasks")
def create_task(body: TaskIn):
    return db.add_task(body.title, body.priority, body.due_date)


@app.patch("/api/tasks/{tid}")
def patch_task(tid: int, body: TaskPatch):
    t = db.update_task(tid, **body.model_dump(exclude_none=True))
    if not t:
        raise HTTPException(404, "Task not found")
    return t


@app.delete("/api/tasks/{tid}")
def delete_task(tid: int):
    if not db.delete_task(tid):
        raise HTTPException(404, "Task not found")
    return {"deleted": tid}


# ---------- documents ----------
@app.get("/api/documents")
def get_documents():
    docs = db.list_documents()
    for d in docs:
        d["chunks"] = len(db.search_chunks(d["id"]))
    return {"documents": docs}


@app.post("/api/documents")
async def upload_document(file: UploadFile = File(...)):
    data = await file.read()
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "File too large")
    if not file.filename:
        raise HTTPException(400, "No filename")
    try:
        doc = documents.ingest_upload(file.filename, data)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception:
        raise HTTPException(500, "Failed to process document")
    doc.pop("path", None)
    return doc


@app.post("/api/documents/ask")
def ask_document(body: DocAskIn):
    doc = db.get_document(body.document_id)
    if not doc:
        raise HTTPException(404, "Document not found")
    context, _chunks = documents.get_context(body.document_id, body.question)
    if not context:
        raise HTTPException(400, "Document has no extractable text")
    lang = body.language or assistant.detect_language(body.question)
    lang_name = {"en": "English", "hi": "Hindi", "ta": "Tamil", "te": "Telugu", "ur": "Urdu", "bn": "Bengali", "hinglish": "Hinglish"}.get(lang, "English")
    prompt = (
        f"Answer the user's question using ONLY the document context below. "
        f"Reply in {lang_name}. If the answer is not in the document, say so clearly. "
        f"Cite the page number like [Page N] when possible. Do not invent quotes.\n\n"
        f"DOCUMENT CONTEXT:\n{context}\n\nQUESTION: {body.question}"
    )
    try:
        answer = llm.ask(prompt, system="You are a document assistant. Answer concisely and cite pages.")
        return {"answer": answer.strip(), "document_id": body.document_id, "language": lang}
    except Exception:
        raise HTTPException(502, "AI service unavailable")


@app.delete("/api/documents/{did}")
def remove_document(did: int):
    if not db.delete_document(did):
        raise HTTPException(404, "Document not found")
    return {"deleted": did}


# ---------- language learning ----------
@app.post("/api/learn/correct")
def learn_correct(body: dict):
    sentence = body.get("sentence", "").strip()
    if not sentence or len(sentence) > 1000:
        raise HTTPException(400, "Invalid sentence")
    target = body.get("target", "en")
    try:
        out = llm.ask(
            f"Correct the English grammar of this sentence and explain briefly in {'Hinglish' if target=='hinglish' else target}:\n\n{sentence}",
            system="You are an English tutor. First give the corrected sentence, then a one-line explanation.",
        )
        return {"feedback": out.strip()}
    except Exception:
        raise HTTPException(502, "AI service unavailable")


# ---------- settings / data controls ----------
@app.get("/api/settings")
def get_settings():
    return {
        "voice_enabled": db.get_setting("voice_enabled", "1"),
        "speech_rate": db.get_setting("speech_rate", "1.0"),
        "theme": db.get_setting("theme", "dark"),
        "text_size": db.get_setting("text_size", "medium"),
        "high_contrast": db.get_setting("high_contrast", "0"),
    }


@app.post("/api/settings")
def set_settings(body: SettingIn):
    db.set_setting(body.key, body.value)
    return {"key": body.key, "value": body.value}


@app.delete("/api/data/all")
def delete_all_data():
    """Delete all user data (reminders, tasks, documents, settings)."""
    import os
    db._connect().executescript(
        "DELETE FROM reminders; DELETE FROM tasks; DELETE FROM document_chunks; "
        "DELETE FROM documents; DELETE FROM settings; DELETE FROM messages;"
    )
    db._connect().commit()
    from .config import UPLOAD_DIR
    for f in UPLOAD_DIR.glob("*"):
        try:
            f.unlink()
        except OSError:
            pass
    return {"deleted": True}


# ---------- static frontend ----------
STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
