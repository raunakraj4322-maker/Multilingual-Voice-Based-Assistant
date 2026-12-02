import io
import os
import sys
import uuid

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Use a temp DB for tests
os.environ.setdefault("DATA_DIR", "")
from backend import config  # noqa: E402


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(config, "UPLOAD_DIR", tmp_path / "uploads")
    config.UPLOAD_DIR.mkdir(exist_ok=True)
    # re-init db module binding — must drop cached per-thread connection
    import backend.db as dbmod
    old = getattr(dbmod._local, "conn", None)
    if old is not None:
        try: old.close()
        except Exception: pass
        dbmod._local.conn = None
    dbmod.DB_PATH = config.DB_PATH
    dbmod.init_db()
    from fastapi.testclient import TestClient
    from backend.main import app
    return TestClient(app)


def sid():
    return uuid.uuid4().hex[:12]


# ---------- language detection ----------
@pytest.mark.parametrize("text,expected", [
    ("hello how are you", "en"),
    ("नमस्ते कैसे हो", "hi"),
    ("வணக்கம் எப்படி இருக்கீங்க", "ta"),
    ("నమస్కారం మీరు ఎలా ఉన్నారు", "te"),
    ("namaste kya haal hai aaj", "hinglish"),
    ("mujhe kal meeting hai", "hinglish"),
])
def test_detect_language(text, expected):
    from backend.assistant import detect_language
    assert detect_language(text) == expected


# ---------- datetime parsing ----------
def test_parse_tomorrow_8pm():
    from backend.assistant import parse_datetime
    r = parse_datetime("remind me tomorrow at 8 pm to call")
    assert r["has_time"] and r["has_date"] and r["due_at"]
    assert "20:00" in r["due_at"] or "08:00" in r["due_at"]
    assert not r["needs_clarification"]


def test_parse_ambiguous_hour():
    from backend.assistant import parse_datetime
    r = parse_datetime("remind me tomorrow at 8 to call")
    assert r["has_time"] and r["ambiguous"] == "am_pm"
    assert r["needs_clarification"]


def test_parse_no_time():
    from backend.assistant import parse_datetime
    r = parse_datetime("remind me about the meeting")
    assert not r["has_time"]


# ---------- reminder flow (unit-level, no LLM) ----------
def test_reminder_create_and_clarify(client):
    s = sid()
    r = client.post("/api/chat", json={"message": "remind me tomorrow at 8 pm to call mom", "session_id": s}).json()
    assert r["intent"] == "reminder_create", r
    assert "call mom" in r["reply"].lower()
    rems = client.get("/api/reminders").json()["reminders"]
    assert len(rems) == 1


def test_reminder_ambiguous_asks_then_confirms(client):
    s = sid()
    r1 = client.post("/api/chat", json={"message": "remind me tomorrow at 8 to stretch", "session_id": s}).json()
    assert r1["needs_clarification"] is True
    r2 = client.post("/api/chat", json={"message": "am", "session_id": s}).json()
    assert r2["intent"] == "reminder_create"
    assert "08:00" in r2["reply"] or "8:00" in r2["reply"]


def test_reminder_missing_time_asks(client):
    s = sid()
    r = client.post("/api/chat", json={"message": "remind me to water plants", "session_id": s}).json()
    assert r["needs_clarification"] is True
    r2 = client.post("/api/chat", json={"message": "tomorrow at 7 am", "session_id": s}).json()
    assert r2["intent"] == "reminder_create"


def test_reminder_delete_requires_confirmation(client):
    s = sid()
    client.post("/api/chat", json={"message": "remind me tomorrow at 9 am to test", "session_id": s})
    r = client.post("/api/chat", json={"message": "delete reminder #1", "session_id": s}).json()
    assert r["needs_clarification"] is True  # asks confirm
    # not deleted yet
    assert len(client.get("/api/reminders").json()["reminders"]) == 1
    r2 = client.post("/api/chat", json={"message": "yes", "session_id": s}).json()
    assert "deleted" in r2["reply"].lower()
    assert len(client.get("/api/reminders").json()["reminders"]) == 0


# ---------- tasks ----------
def test_task_create_and_list(client):
    s = sid()
    r = client.post("/api/chat", json={"message": "add finish report to my tasks", "session_id": s}).json()
    assert r["intent"] == "task_create", r
    r2 = client.post("/api/chat", json={"message": "my tasks", "session_id": s}).json()
    assert r2["intent"] == "task_list"
    assert "finish report" in r2["reply"].lower()


def test_task_complete(client):
    client.post("/api/tasks", json={"title": "test task", "priority": "high"})
    tasks = client.get("/api/tasks").json()["tasks"]
    tid = tasks[0]["id"]
    r = client.patch(f"/api/tasks/{tid}", json={"done": True}).json()
    assert r["done"] == 1


# ---------- translation ----------
def test_translate_hi_en(client):
    r = client.post("/api/translate", json={"text": "नमस्ते, आप कैसे हैं?", "source": "hi", "target": "en"}).json()
    assert r["translated_text"]
    assert r["engine"] in ("llm", "mymemory")


def test_translate_en_ta(client):
    r = client.post("/api/translate", json={"text": "hello, how are you", "source": "en", "target": "ta"}).json()
    assert r["translated_text"]
    assert any("\u0b80" <= c <= "\u0bff" for c in r["translated_text"])  # Tamil script


def test_translate_same_lang(client):
    r = client.post("/api/translate", json={"text": "hello", "source": "en", "target": "en"}).json()
    assert r["translated_text"] == "hello"


# ---------- weather ----------
def test_weather_known_city(client):
    r = client.post("/api/weather", json={"location": "Delhi"})
    assert r.status_code == 200
    w = r.json()
    assert "temperature_c" in w and w["location"]


def test_weather_missing_location_400(client):
    r = client.post("/api/weather", json={"location": ""})
    assert r.status_code in (400, 422)


# ---------- documents ----------
def test_doc_upload_and_ask(client):
    txt = b"Photosynthesis is the process by which plants convert sunlight into energy.\n" * 50
    r = client.post("/api/documents", files={"file": ("test.txt", io.BytesIO(txt), "text/plain")})
    assert r.status_code == 200, r.text
    doc = r.json()
    assert doc["id"]
    # asking requires LLM; just verify the endpoint validates and doesn't 500 on bad doc
    r2 = client.post("/api/documents/ask", json={"document_id": 99999, "question": "hi"})
    assert r2.status_code == 404


def test_doc_invalid_type(client):
    r = client.post("/api/documents", files={"file": ("evil.exe", io.BytesIO(b"MZ"), "application/octet-stream")})
    assert r.status_code == 400


# ---------- misc endpoints ----------
def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_settings_roundtrip(client):
    client.post("/api/settings", json={"key": "theme", "value": "light"})
    s = client.get("/api/settings").json()
    assert s["theme"] == "light"


def test_delete_all_data(client):
    client.post("/api/tasks", json={"title": "x"})
    client.post("/api/reminders", json={"title": "y", "due_at": "2030-01-01T10:00:00"})
    r = client.delete("/api/data/all")
    assert r.status_code == 200
    assert client.get("/api/tasks").json()["tasks"] == []
    assert client.get("/api/reminders").json()["reminders"] == []


def test_learn_correct_validation(client):
    r = client.post("/api/learn/correct", json={"sentence": ""})
    assert r.status_code == 400
