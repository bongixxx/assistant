import re
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

WD = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}


def _unfold(text: str) -> list[str]:
    lines: list[str] = []
    for raw in text.replace("\r\n", "\n").split("\n"):
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]
        else:
            lines.append(raw)
    return lines


def _unescape(v: str) -> str:
    return v.replace("\\n", "\n").replace("\\N", "\n").replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\")


def _escape(v: str) -> str:
    return v.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def parse_dt(value: str, params: dict, default_tz) -> tuple[datetime, bool]:
    if params.get("VALUE") == "DATE" or len(value) == 8:
        return datetime.strptime(value[:8], "%Y%m%d").replace(tzinfo=default_tz), True
    if value.endswith("Z"):
        dt = datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
    else:
        tz = default_tz
        if params.get("TZID"):
            try:
                tz = ZoneInfo(params["TZID"])
            except Exception:
                tz = default_tz
        dt = datetime.strptime(value, "%Y%m%dT%H%M%S").replace(tzinfo=tz)
    return dt.astimezone(default_tz), False


def parse_events(text: str, default_tz) -> list[dict]:
    events: list[dict] = []
    cur: dict | None = None
    for line in _unfold(text):
        if line.strip() == "BEGIN:VEVENT":
            cur = {"title": "", "location": "", "description": "", "uid": "", "rrule": None}
            continue
        if line.strip() == "END:VEVENT":
            if cur and "start" in cur:
                if "end" not in cur:
                    cur["end"] = cur["start"] + (timedelta(days=1) if cur.get("all_day") else timedelta(0))
                events.append(cur)
            cur = None
            continue
        if cur is None or ":" not in line:
            continue
        head, _, value = line.partition(":")
        parts = head.split(";")
        name = parts[0].upper()
        params = {k.upper(): v for k, _, v in (p.partition("=") for p in parts[1:])}
        try:
            if name == "SUMMARY":
                cur["title"] = _unescape(value)
            elif name == "LOCATION":
                cur["location"] = _unescape(value)
            elif name == "DESCRIPTION":
                cur["description"] = _unescape(value)
            elif name == "UID":
                cur["uid"] = value.strip()
            elif name == "RRULE":
                cur["rrule"] = value.strip()
            elif name == "DTSTART":
                cur["start"], cur["all_day"] = parse_dt(value.strip(), params, default_tz)
            elif name == "DTEND":
                cur["end"], _ = parse_dt(value.strip(), params, default_tz)
        except ValueError:
            continue
    return events


def _candidates(start: datetime, freq, interval: int, byday):
    if freq == "DAILY":
        k = 0
        while True:
            yield start + timedelta(days=interval * k)
            k += 1
    elif freq == "WEEKLY":
        days = sorted({WD[d[-2:]] for d in byday.split(",") if d[-2:] in WD}) if byday else [start.weekday()]
        monday = start.date() - timedelta(days=start.weekday())
        k = 0
        while True:
            base = monday + timedelta(weeks=interval * k)
            for wd in days:
                cand = datetime.combine(base + timedelta(days=wd), start.timetz())
                if cand >= start:
                    yield cand
            k += 1
    else:
        yield start


def occurrences(ev: dict, range_start: datetime, range_end: datetime):
    if not ev.get("rrule"):
        if ev["end"] >= range_start and ev["start"] < range_end:
            yield ev
        return
    rule = {k.upper(): v for k, _, v in (p.partition("=") for p in ev["rrule"].split(";"))}
    interval = max(int(rule.get("INTERVAL", 1) or 1), 1)
    count = int(rule["COUNT"]) if rule.get("COUNT") else None
    until = None
    if rule.get("UNTIL"):
        try:
            until, _ = parse_dt(rule["UNTIL"], {}, ev["start"].tzinfo)
        except ValueError:
            until = None
    dur = ev["end"] - ev["start"]
    n = 0
    for cand in _candidates(ev["start"], rule.get("FREQ"), interval, rule.get("BYDAY")):
        n += 1
        if (until and cand > until) or (count and n > count) or cand >= range_end or n > 5000:
            break
        if cand + dur >= range_start:
            yield {**ev, "start": cand, "end": cand + dur}


def new_calendar() -> str:
    return "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//pomoshnik//RU\r\nEND:VCALENDAR\r\n"


def build_event(title: str, start: datetime, end: datetime, description: str = "",
                location: str = "", uid: str | None = None) -> tuple[str, str]:
    uid = uid or f"{uuid.uuid4()}@pomoshnik"
    fmt = "%Y%m%dT%H%M%SZ"
    utc = timezone.utc
    lines = ["BEGIN:VEVENT", f"UID:{uid}",
             f"DTSTAMP:{datetime.now(utc).strftime(fmt)}",
             f"DTSTART:{start.astimezone(utc).strftime(fmt)}",
             f"DTEND:{end.astimezone(utc).strftime(fmt)}",
             f"SUMMARY:{_escape(title)}"]
    if location:
        lines.append(f"LOCATION:{_escape(location)}")
    if description:
        lines.append(f"DESCRIPTION:{_escape(description)}")
    lines.append("END:VEVENT")
    return uid, "\r\n".join(lines) + "\r\n"


def add_event_to_text(calendar_text: str, vevent: str) -> str:
    idx = calendar_text.rfind("END:VCALENDAR")
    if idx == -1:
        calendar_text = new_calendar()
        idx = calendar_text.rfind("END:VCALENDAR")
    return calendar_text[:idx] + vevent + calendar_text[idx:]


def remove_event_from_text(calendar_text: str, uid: str) -> tuple[str, bool]:
    pattern = re.compile(r"BEGIN:VEVENT.*?END:VEVENT\r?\n?", re.S)
    removed = False

    def repl(m):
        nonlocal removed
        if re.search(rf"^UID:{re.escape(uid)}\s*$", m.group(0), re.M):
            removed = True
            return ""
        return m.group(0)

    return pattern.sub(repl, calendar_text), removed
