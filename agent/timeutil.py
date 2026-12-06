import os
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo


def local_tz():
    name = os.getenv("TZ_NAME")
    if name:
        try:
            return ZoneInfo(name)
        except Exception:
            pass
    return datetime.now().astimezone().tzinfo or timezone(timedelta(0))


def parse_local(value: str) -> datetime:
    v = value.strip().replace(" ", "T")
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(v, fmt).replace(tzinfo=local_tz())
        except ValueError:
            continue
    raise ValueError("ожидается формат ГГГГ-ММ-ДД или ГГГГ-ММ-ДДTЧЧ:ММ (местное время)")


def to_utc_str(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")


def now_utc_str() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")


def from_utc_str(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)


def fmt_local(dt: datetime) -> str:
    return dt.astimezone(local_tz()).strftime("%d.%m.%Y %H:%M")
