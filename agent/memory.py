"""Этап 6: память.

Краткосрочная: история диалога (сессия) хранится в SQLite и переживает перезапуск.
Долговременная:
  - remember / recall / forget: заметки с гибридным поиском (векторы эмбеддингов + ключевые слова);
  - workspace/OWNER.md: стабильные факты о владельце, всегда попадают в системный промпт.
Эмбеддинги берутся через LLM-шлюз. Если они недоступны, поиск продолжает работать по ключевым словам.
"""
import json
import math
import os
import re
from array import array

from . import db
from . import fs_tools
from .tools import tool

EMBED_MODEL = os.getenv("EMBED_MODEL", "embed")     # пусто = только поиск по ключевым словам
OWNER_FILE = fs_tools.WORKSPACE / "OWNER.md"
OWNER_MAX_CHARS = 3000
_embeddings_ok: bool | None = None


# --- краткосрочная память: сессии ---------------------------------------------
def save_session(session_id: str, messages: list[dict]) -> None:
    c = db.conn()
    with c:
        c.execute("INSERT INTO sessions(id) VALUES (?) ON CONFLICT(id) DO UPDATE SET updated_at=datetime('now')",
                  (session_id,))
        c.execute("DELETE FROM messages WHERE session_id=?", (session_id,))
        c.executemany(
            "INSERT INTO messages(session_id, seq, payload) VALUES (?,?,?)",
            [(session_id, i, json.dumps(m, ensure_ascii=False)) for i, m in enumerate(messages)],
        )


def load_session(session_id: str) -> list[dict]:
    rows = db.conn().execute(
        "SELECT payload FROM messages WHERE session_id=? ORDER BY seq", (session_id,)).fetchall()
    return [json.loads(r["payload"]) for r in rows]


def delete_session(session_id: str) -> None:
    c = db.conn()
    with c:
        c.execute("DELETE FROM messages WHERE session_id=?", (session_id,))


# --- эмбеддинги и поиск ------------------------------------------------------------
def _embed(texts: list[str]) -> list[list[float]] | None:
    global _embeddings_ok
    if not EMBED_MODEL:
        return None
    try:
        from .llm import embed
        vecs = embed(texts, model=EMBED_MODEL)
        _embeddings_ok = True
        return vecs
    except Exception:
        _embeddings_ok = False
        return None


def _pack(vec: list[float]) -> bytes:
    return array("f", vec).tobytes()


def _unpack(blob: bytes) -> array:
    a = array("f")
    a.frombytes(blob)
    return a


def _cosine(a, b) -> float:
    if len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def _stems(text: str) -> set[str]:
    """Основы слов (первые 5 букв), чтобы «отчёт» находил «отчёта» без морфологии."""
    return {w[:5] for w in re.findall(r"\w+", text.lower()) if len(w) >= 3}


def probe() -> str:
    """Проверка при старте: работают ли эмбеддинги."""
    if not EMBED_MODEL:
        return "эмбеддинги отключены, поиск по ключевым словам"
    ok = _embed(["проверка"]) is not None
    return "векторный поиск включён" if ok else "эмбеддинги недоступны, поиск по ключевым словам"


def backfill() -> None:
    """Дописывает эмбеддинги тем заметкам, у которых их нет (например, сохранённым при сбое шлюза)."""
    rows = db.conn().execute("SELECT id, text FROM memories WHERE embedding IS NULL").fetchall()
    if not rows:
        return
    vecs = _embed([r["text"] for r in rows])
    if vecs:
        c = db.conn()
        with c:
            for r, v in zip(rows, vecs):
                c.execute("UPDATE memories SET embedding=? WHERE id=?", (_pack(v), r["id"]))


# --- инструменты долговременной памяти ------------------------------------------
@tool(
    "Запомнить факт, событие или договорённость в долговременную память (с возможностью поиска позже). "
    "Пиши самодостаточный текст с датами и именами. Для стабильных фактов о владельце "
    "(имя, предпочтения, привычки) используй owner_note.",
    {"type": "object", "properties": {
        "text": {"type": "string", "description": "что запомнить, одним-двумя предложениями"},
        "tags": {"type": "string", "description": "необязательно: теги через запятую"},
    }, "required": ["text"]},
)
def remember(text: str, tags: str = "") -> str:
    text = text.strip()
    if not text:
        return "ERROR: пустой текст"
    c = db.conn()
    dup = c.execute("SELECT id FROM memories WHERE text=?", (text,)).fetchone()
    if dup:
        return f"OK: такая запись уже есть (#{dup['id']})"
    vecs = _embed([text])
    with c:
        cur = c.execute("INSERT INTO memories(text, tags, embedding) VALUES (?,?,?)",
                        (text, tags, _pack(vecs[0]) if vecs else None))
    mode = "с эмбеддингом" if vecs else "без эмбеддинга, поиск по словам"
    return f"OK: запомнено (#{cur.lastrowid}, {mode})"


@tool(
    "Найти в долговременной памяти записи, относящиеся к запросу. Вызывай, когда нужны сведения "
    "из прошлого или пользователь спрашивает «что я просил/говорил/планировал».",
    {"type": "object", "properties": {
        "query": {"type": "string"},
        "limit": {"type": "integer", "description": "сколько записей вернуть, по умолчанию 5"},
    }, "required": ["query"]},
)
def recall(query: str, limit: int = 5) -> str:
    rows = db.conn().execute("SELECT id, text, tags, created_at, embedding FROM memories").fetchall()
    if not rows:
        return "Память пуста."
    qs = _stems(query)
    qvec = None
    if any(r["embedding"] for r in rows):
        v = _embed([query])
        qvec = v[0] if v else None

    scored = []
    for r in rows:
        ts = _stems(r["text"] + " " + r["tags"])
        kw = len(qs & ts) / len(qs) if qs else 0.0
        if qvec is not None and r["embedding"]:
            score = 0.75 * _cosine(qvec, _unpack(r["embedding"])) + 0.25 * kw
            if score < 0.15:
                continue
        else:
            score = kw
            if score <= 0:
                continue
        scored.append((score, r))
    scored.sort(key=lambda x: x[0], reverse=True)
    if not scored:
        return "Ничего подходящего в памяти не найдено."
    return "\n".join(
        f"#{r['id']} [{r['created_at'][:10]}] {r['text']}" + (f" (теги: {r['tags']})" if r["tags"] else "")
        for _, r in scored[:max(1, min(limit, 20))]
    )


@tool(
    "Удалить запись из долговременной памяти по номеру (id из результатов recall).",
    {"type": "object", "properties": {"id": {"type": "integer"}}, "required": ["id"]},
)
def forget(id: int) -> str:
    c = db.conn()
    with c:
        n = c.execute("DELETE FROM memories WHERE id=?", (id,)).rowcount
    return f"OK: запись #{id} удалена" if n else f"ERROR: записи #{id} нет"


# --- заметки о владельце (файл) ----------------------------------------------------
@tool(
    "Записать стабильный факт о владельце в его профиль (имя, предпочтения, привычки, важные люди). "
    "Профиль всегда виден в начале каждого диалога. Не используй для разовых событий, для них remember.",
    {"type": "object", "properties": {"fact": {"type": "string"}}, "required": ["fact"]},
)
def owner_note(fact: str) -> str:
    fact = fact.strip().lstrip("-• ").strip()
    if not fact:
        return "ERROR: пустой факт"
    OWNER_FILE.parent.mkdir(parents=True, exist_ok=True)
    existing = OWNER_FILE.read_text(encoding="utf-8") if OWNER_FILE.is_file() else "# Профиль владельца\n"
    if fact in existing:
        return "OK: этот факт уже записан"
    if not existing.endswith("\n"):
        existing += "\n"
    OWNER_FILE.write_text(existing + f"- {fact}\n", encoding="utf-8")
    return "OK: факт добавлен в профиль владельца"


def prompt_section() -> str:
    """Фрагмент системного промпта: правила работы с памятью и профиль владельца."""
    text = (
        "# Память\n"
        "У тебя есть долговременная память. Когда пользователь просит что-то запомнить, вызывай remember. "
        "Когда нужны сведения из прошлого, сначала вызови recall. Стабильные факты о владельце "
        "записывай через owner_note."
    )
    if OWNER_FILE.is_file():
        owner = OWNER_FILE.read_text(encoding="utf-8").strip()
        if owner:
            text += "\n\n# Что известно о владельце\n" + owner[:OWNER_MAX_CHARS]
    return text
