"""Общая SQLite-база ассистента: история сессий, долговременная память (и позже очередь задач).
Один файл на все интерфейсы (CLI, Telegram) - поэтому начатое в одном можно продолжить в другом."""
import os
import sqlite3
import threading
from pathlib import Path

DB_PATH = Path(os.getenv("ASSISTANT_DB", "data/assistant.db"))
_local = threading.local()

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS messages (
    session_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    payload TEXT NOT NULL,
    PRIMARY KEY (session_id, seq)
);
CREATE TABLE IF NOT EXISTS memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    tags TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    embedding BLOB
);
"""


def conn() -> sqlite3.Connection:
    """Своё соединение на каждый поток (Telegram-бот работает в других потоках)."""
    c = getattr(_local, "conn", None)
    if c is None:
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(DB_PATH, timeout=30)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(SCHEMA)
        _local.conn = c
    return c
