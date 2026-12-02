import json
import sqlite3
import threading
from datetime import datetime, timezone
from contextlib import contextmanager

from .config import DB_PATH

_local = threading.local()

SCHEMA = """
CREATE TABLE IF NOT EXISTS reminders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    due_at TEXT NOT NULL,
    recur TEXT,
    done INTEGER DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    priority TEXT DEFAULT 'medium',
    due_date TEXT,
    done INTEGER DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    filename TEXT NOT NULL,
    path TEXT NOT NULL,
    pages INTEGER,
    uploaded_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS document_chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page INTEGER,
    chunk_index INTEGER,
    text TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, id);
"""


def _connect():
    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        _local.conn = conn
    return conn


def init_db():
    conn = _connect()
    conn.executescript(SCHEMA)
    conn.commit()


@contextmanager
def tx():
    conn = _connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------- reminders ----------
def add_reminder(title: str, due_at: str, recur: str | None = None) -> dict:
    with tx() as c:
        cur = c.execute(
            "INSERT INTO reminders(title, due_at, recur, created_at) VALUES (?,?,?,?)",
            (title, due_at, recur, now_iso()),
        )
        row = c.execute("SELECT * FROM reminders WHERE id=?", (cur.lastrowid,)).fetchone()
        return dict(row)


def list_reminders(include_done=False) -> list[dict]:
    q = "SELECT * FROM reminders" + ("" if include_done else " WHERE done=0") + " ORDER BY due_at"
    return [dict(r) for r in _connect().execute(q).fetchall()]


def get_reminder(rid: int) -> dict | None:
    r = _connect().execute("SELECT * FROM reminders WHERE id=?", (rid,)).fetchone()
    return dict(r) if r else None


def update_reminder(rid: int, **fields) -> dict | None:
    allowed = {"title", "due_at", "recur", "done"}
    sets = {k: v for k, v in fields.items() if k in allowed}
    if not sets:
        return get_reminder(rid)
    sql = "UPDATE reminders SET " + ", ".join(f"{k}=?" for k in sets) + " WHERE id=?"
    with tx() as c:
        c.execute(sql, (*sets.values(), rid))
    return get_reminder(rid)


def delete_reminder(rid: int) -> bool:
    with tx() as c:
        cur = c.execute("DELETE FROM reminders WHERE id=?", (rid,))
        return cur.rowcount > 0


# ---------- tasks ----------
def add_task(title: str, priority: str = "medium", due_date: str | None = None) -> dict:
    if priority not in ("low", "medium", "high"):
        priority = "medium"
    with tx() as c:
        cur = c.execute(
            "INSERT INTO tasks(title, priority, due_date, created_at) VALUES (?,?,?,?)",
            (title, priority, due_date, now_iso()),
        )
        return dict(c.execute("SELECT * FROM tasks WHERE id=?", (cur.lastrowid,)).fetchone())


def list_tasks(include_done=False) -> list[dict]:
    q = "SELECT * FROM tasks" + ("" if include_done else " WHERE done=0") + " ORDER BY created_at DESC"
    return [dict(r) for r in _connect().execute(q).fetchall()]


def update_task(tid: int, **fields) -> dict | None:
    allowed = {"title", "priority", "due_date", "done"}
    sets = {k: v for k, v in fields.items() if k in allowed}
    if "priority" in sets and sets["priority"] not in ("low", "medium", "high"):
        del sets["priority"]
    if not sets:
        return next((t for t in list_tasks(True) if t["id"] == tid), None)
    sql = "UPDATE tasks SET " + ", ".join(f"{k}=?" for k in sets) + " WHERE id=?"
    with tx() as c:
        c.execute(sql, (*sets.values(), tid))
    r = _connect().execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
    return dict(r) if r else None


def delete_task(tid: int) -> bool:
    with tx() as c:
        cur = c.execute("DELETE FROM tasks WHERE id=?", (tid,))
        return cur.rowcount > 0


# ---------- documents ----------
def add_document(filename: str, path: str, pages: int | None) -> dict:
    with tx() as c:
        cur = c.execute(
            "INSERT INTO documents(filename, path, pages, uploaded_at) VALUES (?,?,?,?)",
            (filename, path, pages, now_iso()),
        )
        return dict(c.execute("SELECT * FROM documents WHERE id=?", (cur.lastrowid,)).fetchone())


def list_documents() -> list[dict]:
    return [dict(r) for r in _connect().execute("SELECT * FROM documents ORDER BY id DESC").fetchall()]


def get_document(did: int) -> dict | None:
    r = _connect().execute("SELECT * FROM documents WHERE id=?", (did,)).fetchone()
    return dict(r) if r else None


def add_chunks(document_id: int, chunks: list[tuple[int | None, int, str]]):
    with tx() as c:
        for page, idx, text in chunks:
            c.execute(
                "INSERT INTO document_chunks(document_id, page, chunk_index, text) VALUES (?,?,?,?)",
                (document_id, page, idx, text),
            )


def search_chunks(document_id: int, limit: int = 30) -> list[dict]:
    return [
        dict(r)
        for r in _connect()
        .execute("SELECT * FROM document_chunks WHERE document_id=? ORDER BY page, chunk_index", (document_id,))
        .fetchall()
    ][:limit]


def delete_document(did: int) -> bool:
    doc = get_document(did)
    if not doc:
        return False
    try:
        import os

        os.remove(doc["path"])
    except OSError:
        pass
    with tx() as c:
        c.execute("DELETE FROM document_chunks WHERE document_id=?", (did,))
        cur = c.execute("DELETE FROM documents WHERE id=?", (did,))
        return cur.rowcount > 0


# ---------- settings ----------
def get_setting(key: str, default=None):
    r = _connect().execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return r["value"] if r else default


def set_setting(key: str, value: str):
    with tx() as c:
        c.execute(
            "INSERT INTO settings(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )


def delete_setting(key: str) -> bool:
    with tx() as c:
        return c.execute("DELETE FROM settings WHERE key=?", (key,)).rowcount > 0


# ---------- chat history ----------
def add_message(session_id: str, role: str, content: str):
    with tx() as c:
        c.execute(
            "INSERT INTO messages(session_id, role, content, created_at) VALUES (?,?,?,?)",
            (session_id, role, content, now_iso()),
        )


def list_messages(session_id: str, limit: int = 300) -> list[dict]:
    return [
        dict(r)
        for r in _connect()
        .execute(
            "SELECT role, content, created_at FROM messages WHERE session_id=? ORDER BY id DESC LIMIT ?",
            (session_id, limit),
        )
        .fetchall()
    ][::-1]


def clear_messages(session_id: str):
    with tx() as c:
        c.execute("DELETE FROM messages WHERE session_id=?", (session_id,))
