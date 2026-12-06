import os
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from .timeutil import fmt_local, from_utc_str, now_utc_str, parse_local, to_utc_str
from .tools import tool

REPEAT_STEP = {"daily": timedelta(days=1), "weekly": timedelta(weeks=1)}


def _db() -> sqlite3.Connection:
    path = Path(os.getenv("AGENT_DB", "data/assistant.db"))
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS reminders ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT NOT NULL, run_at TEXT NOT NULL, "
        "repeat TEXT NOT NULL DEFAULT 'none', status TEXT NOT NULL DEFAULT 'pending')")
    return conn


def add_reminder(text: str, run_at_utc: str, repeat: str = "none") -> int:
    with _db() as c:
        return c.execute("INSERT INTO reminders(text, run_at, repeat) VALUES (?, ?, ?)",
                         (text, run_at_utc, repeat)).lastrowid


def pending() -> list[dict]:
    with _db() as c:
        rows = c.execute("SELECT id, text, run_at, repeat FROM reminders "
                         "WHERE status='pending' ORDER BY run_at").fetchall()
    return [dict(r) for r in rows]


def cancel(task_id: int) -> bool:
    with _db() as c:
        return c.execute("UPDATE reminders SET status='cancelled' WHERE id=? AND status='pending'",
                         (task_id,)).rowcount == 1


def claim_due(now_utc: str | None = None) -> list[dict]:
    now_utc = now_utc or now_utc_str()
    claimed = []
    with _db() as c:
        rows = c.execute("SELECT id, text, run_at, repeat FROM reminders "
                         "WHERE status='pending' AND run_at<=? ORDER BY run_at", (now_utc,)).fetchall()
        for r in rows:
            if c.execute("UPDATE reminders SET status='done' WHERE id=? AND status='pending'",
                         (r["id"],)).rowcount != 1:
                continue
            claimed.append(dict(r))
            step = REPEAT_STEP.get(r["repeat"])
            if step:
                nxt, now_dt = from_utc_str(r["run_at"]), from_utc_str(now_utc)
                while nxt <= now_dt:
                    nxt += step
                c.execute("INSERT INTO reminders(text, run_at, repeat) VALUES (?, ?, ?)",
                          (r["text"], to_utc_str(nxt), r["repeat"]))
    return claimed


class ReminderWorker(threading.Thread):
    def __init__(self, deliver: Callable[[str, dict], None], interval: float = 5.0):
        super().__init__(daemon=True)
        self.deliver, self.interval = deliver, interval
        self._stop_event = threading.Event()

    def stop(self) -> None:
        self._stop_event.set()

    def run(self) -> None:
        while not self._stop_event.is_set():
            try:
                for item in claim_due():
                    self.deliver(item["text"], item)
            except Exception as e:
                print(f"[reminders] ошибка: {e}")
            time.sleep(self.interval)


@tool(
    "Поставить напоминание. Укажи либо at (местное время, ГГГГ-ММ-ДДTЧЧ:ММ), либо in_minutes. "
    "Текущее время можно узнать через get_time. repeat: none, daily или weekly.",
    {"type": "object", "properties": {
        "text": {"type": "string", "description": "о чём напомнить"},
        "at": {"type": "string", "description": "местное время ГГГГ-ММ-ДДTЧЧ:ММ"},
        "in_minutes": {"type": "integer", "description": "через сколько минут"},
        "repeat": {"type": "string", "enum": ["none", "daily", "weekly"]},
    }, "required": ["text"]},
)
def set_reminder(text: str, at: str = "", in_minutes: int = 0, repeat: str = "none") -> str:
    if repeat not in ("none", "daily", "weekly"):
        return "ERROR: repeat должен быть none, daily или weekly"
    if in_minutes:
        when = datetime.now(timezone.utc) + timedelta(minutes=int(in_minutes))
    elif at:
        try:
            when = parse_local(at)
        except ValueError as e:
            return f"ERROR: {e}"
    else:
        return "ERROR: укажите at (местное время) или in_minutes"
    if when <= datetime.now(timezone.utc):
        return "ERROR: время напоминания уже прошло"
    task_id = add_reminder(text, to_utc_str(when), repeat)
    suffix = {"none": "", "daily": ", повтор каждый день", "weekly": ", повтор каждую неделю"}[repeat]
    return f"Напоминание №{task_id} поставлено на {fmt_local(when)}{suffix}"


@tool("Показать активные напоминания.")
def list_reminders() -> str:
    items = pending()
    if not items:
        return "Активных напоминаний нет"
    return "\n".join(f"№{i['id']} {fmt_local(from_utc_str(i['run_at']))} {i['text']}"
                     + (f" ({i['repeat']})" if i["repeat"] != "none" else "") for i in items)


@tool(
    "Отменить напоминание по номеру.",
    {"type": "object", "properties": {"id": {"type": "integer"}}, "required": ["id"]},
)
def cancel_reminder(id: int) -> str:
    return "Напоминание отменено" if cancel(int(id)) else "ERROR: активное напоминание с таким номером не найдено"
