import os
from datetime import timedelta
from pathlib import Path

from . import ics
from .timeutil import fmt_local, local_tz, parse_local
from .tools import tool


def _path() -> Path:
    custom = os.getenv("CALENDAR_FILE")
    if custom:
        return Path(custom)
    return Path(os.getenv("AGENT_WORKSPACE", "workspace")) / "calendar.ics"


def _read() -> str:
    p = _path()
    return p.read_text(encoding="utf-8") if p.is_file() else ics.new_calendar()


def _write(text: str) -> None:
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8", newline="")


@tool(
    "Добавить событие в личный календарь. Время местное, формат ГГГГ-ММ-ДДTЧЧ:ММ. "
    "Если конец не указан, событие длится час.",
    {"type": "object", "properties": {
        "title": {"type": "string"},
        "start": {"type": "string", "description": "начало, ГГГГ-ММ-ДДTЧЧ:ММ"},
        "end": {"type": "string", "description": "конец, необязательно"},
        "description": {"type": "string"},
        "location": {"type": "string"},
    }, "required": ["title", "start"]},
)
def add_event(title: str, start: str, end: str = "", description: str = "", location: str = "") -> str:
    try:
        s = parse_local(start)
        e = parse_local(end) if end else s + timedelta(hours=1)
    except ValueError as err:
        return f"ERROR: {err}"
    if e < s:
        return "ERROR: конец раньше начала"
    uid, vevent = ics.build_event(title, s, e, description, location)
    _write(ics.add_event_to_text(_read(), vevent))
    return f"Событие «{title}» добавлено на {fmt_local(s)} (id: {uid})"


@tool(
    "Показать события личного календаря за период. Даты в формате ГГГГ-ММ-ДД.",
    {"type": "object", "properties": {
        "date_from": {"type": "string"},
        "date_to": {"type": "string", "description": "включительно, по умолчанию один день"},
    }, "required": ["date_from"]},
)
def list_events(date_from: str, date_to: str = "") -> str:
    try:
        a = parse_local(date_from)
        b = parse_local(date_to) + timedelta(days=1) if date_to else a + timedelta(days=1)
    except ValueError as err:
        return f"ERROR: {err}"
    found = []
    for ev in ics.parse_events(_read(), local_tz()):
        found.extend(ics.occurrences(ev, a, b))
    if not found:
        return "Событий нет"
    found.sort(key=lambda e: e["start"])
    return "\n".join(f"{fmt_local(e['start'])} {e['title']}" + (f" ({e['location']})" if e["location"] else "")
                     + f" [id: {e['uid']}]" for e in found)


@tool(
    "Удалить событие личного календаря по id.",
    {"type": "object", "properties": {"uid": {"type": "string"}}, "required": ["uid"]},
)
def delete_event(uid: str) -> str:
    text, removed = ics.remove_event_from_text(_read(), uid)
    if not removed:
        return "ERROR: событие с таким id не найдено"
    _write(text)
    return "Событие удалено"
