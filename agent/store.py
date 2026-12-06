import json
import os
import sqlite3
from pathlib import Path

DEFAULT_SESSION = "main"
HISTORY_LIMIT = 40


def _conn() -> sqlite3.Connection:
    path = Path(os.getenv("AGENT_DB", "data/assistant.db"))
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS messages ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, session TEXT NOT NULL, "
        "payload TEXT NOT NULL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session, id)")
    return conn


def load(session: str = DEFAULT_SESSION, limit: int = HISTORY_LIMIT) -> list[dict]:
    with _conn() as conn:
        rows = conn.execute(
            "SELECT payload FROM messages WHERE session = ? ORDER BY id DESC LIMIT ?",
            (session, limit),
        ).fetchall()
    history = [json.loads(r[0]) for r in reversed(rows)]
    while history and history[0].get("role") != "user":
        history.pop(0)
    return history


def save(session: str, messages: list[dict]) -> None:
    if not messages:
        return
    with _conn() as conn:
        conn.executemany(
            "INSERT INTO messages (session, payload) VALUES (?, ?)",
            [(session, json.dumps(m, ensure_ascii=False)) for m in messages],
        )


def clear(session: str = DEFAULT_SESSION) -> None:
    with _conn() as conn:
        conn.execute("DELETE FROM messages WHERE session = ?", (session,))


def run_with_history(user_text: str, turn, make_system, session: str = DEFAULT_SESSION) -> str:
    messages = [{"role": "system", "content": make_system()}] + load(session)
    before = len(messages)
    messages.append({"role": "user", "content": user_text})
    answer = turn(messages)
    save(session, messages[before:])
    return answer
