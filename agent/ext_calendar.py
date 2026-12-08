import os
import time
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

from . import ics
from .timeutil import fmt_local, local_tz, parse_local
from .tools import tool

CACHE_SECONDS = 600
_cache: dict[str, tuple[float, str]] = {}


def _download(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "assistant/1.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _load(source: str) -> str:
    if os.path.exists(source):
        return Path(source).read_text(encoding="utf-8")
    cached = _cache.get(source)
    if cached and time.time() - cached[0] < CACHE_SECONDS:
        return cached[1]
    text = _download(source.replace("webcal://", "https://"))
    _cache[source] = (time.time(), text)
    return text


@tool(
    "Внешний календарь только для чтения: расписание теннисных турниров и матчей (Tennis TV), ближайшие события. "
    "Вызывай на вопросы про теннис, турниры, матчи, расписание. "
    "Даты ГГГГ-ММ-ДД. Без аргументов показывает ближайшие 60 дней.",
    {"type": "object", "properties": {
        "date_from": {"type": "string"},
        "date_to": {"type": "string", "description": "включительно"},
    }},
)
def external_schedule(date_from: str = "", date_to: str = "") -> str:
    source = os.getenv("EXT_CALENDAR_URL", "")
    if not source:
        return "ERROR: не задан EXT_CALENDAR_URL (ссылка на .ics внешнего календаря)"
    try:
        a = parse_local(date_from) if date_from else datetime.now(local_tz()).replace(hour=0, minute=0, second=0, microsecond=0)
        b = parse_local(date_to) + timedelta(days=1) if date_to else a + timedelta(days=60)
    except ValueError as err:
        return f"ERROR: {err}"
    try:
        text = _load(source)
    except Exception as err:
        return f"ERROR: не удалось загрузить календарь: {err}"
    found = []
    for ev in ics.parse_events(text, local_tz()):
        found.extend(ics.occurrences(ev, a, b))
    if not found:
        return "В этом периоде событий нет"
    found.sort(key=lambda e: e["start"])
    return "\n".join(f"{fmt_local(e['start'])} {e['title']}" + (f" ({e['location']})" if e["location"] else "")
                     for e in found[:40])
