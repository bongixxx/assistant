"""Этап 4: работа с context window и compaction (сжатие контекста).

Следим за размером промпта. Когда он переваливает за порог (по умолчанию 70% окна),
старая часть диалога сворачивается в краткую сводку отдельным вызовом LLM (через шлюз),
а последние сообщения остаются как есть.
"""
import json
import os

from .llm import chat

CONTEXT_WINDOW = int(os.getenv("CONTEXT_WINDOW", "32000"))   # размер окна модели, токенов
THRESHOLD = float(os.getenv("COMPACT_THRESHOLD", "0.7"))     # доля окна, после которой сжимаем
KEEP_LAST = int(os.getenv("COMPACT_KEEP_LAST", "6"))         # сколько последних сообщений не трогаем
SUMMARY_PREFIX = "Сводка предыдущей части диалога:"
CHARS_PER_TOKEN = 3  # грубая оценка для русского текста и кода

_state = {"tokens": None, "n": 0}  # точное число токенов по ответу шлюза и длина истории в тот момент


def _msg_chars(m: dict) -> int:
    n = len(m.get("content") or "")
    if m.get("tool_calls"):
        n += len(json.dumps(m["tool_calls"], ensure_ascii=False))
    return n


def estimate_tokens(messages: list[dict]) -> int:
    return sum(_msg_chars(m) for m in messages) // CHARS_PER_TOKEN


def record_usage(n_messages: int, prompt_tokens: int | None) -> None:
    """Запоминаем точное значение prompt_tokens из ответа шлюза."""
    if prompt_tokens:
        _state["tokens"] = prompt_tokens
        _state["n"] = n_messages


def current_tokens(messages: list[dict]) -> int:
    """Точное значение с прошлого вызова + оценка сообщений, добавленных после него."""
    if _state["tokens"] is not None and _state["n"] <= len(messages):
        return _state["tokens"] + estimate_tokens(messages[_state["n"]:])
    return estimate_tokens(messages)


def stats(messages: list[dict]) -> str:
    t = current_tokens(messages)
    return (f"сообщений: {len(messages)}, ~{t} токенов из {CONTEXT_WINDOW} "
            f"({t * 100 // CONTEXT_WINDOW}%), порог сжатия {int(THRESHOLD * 100)}%")


def _find_cut(messages: list[dict]) -> int | None:
    """Граница сжатия: начало одного из последних ходов (сообщение пользователя).
    Так не разрываются пары «вызов инструмента -> результат»."""
    cut = len(messages) - KEEP_LAST
    while cut > 1 and messages[cut]["role"] != "user":
        cut -= 1
    if cut <= 1:
        return None
    head = messages[1:cut]
    if all(m["role"] == "system" for m in head):
        return None
    return cut


def _transcript(msgs: list[dict]) -> str:
    lines = []
    for m in msgs:
        role = m["role"]
        if role == "assistant" and m.get("tool_calls"):
            if m.get("content"):
                lines.append(f"assistant: {m['content']}")
            for c in m["tool_calls"]:
                args = (c["function"].get("arguments") or "")[:300]
                lines.append(f"[вызов {c['function']['name']}({args})]")
        elif role == "tool":
            lines.append(f"[результат] {(m.get('content') or '')[:500]}")
        else:
            lines.append(f"{role}: {m.get('content') or ''}")
    text = "\n".join(lines)
    return text[-60000:]  # сама расшифровка тоже не должна переполнить окно


SUMMARY_SYSTEM = (
    "Ты сжимаешь историю диалога ИИ-ассистента с владельцем. Напиши краткую сводку на русском, "
    "сохранив: цели и просьбы пользователя, принятые решения, важные факты о пользователе, "
    "имена созданных или изменённых файлов, результаты выполненных команд и незавершённые задачи. "
    "Если в начале есть предыдущая сводка, объедини её с новыми событиями. Без вступлений, только суть."
)


def _shrink_tool_outputs(messages: list[dict]) -> int:
    """Запасной вариант, если сжимать нечего: обрезаем старые длинные результаты инструментов."""
    freed = 0
    for m in messages[1:-4]:
        if m["role"] == "tool" and len(m.get("content") or "") > 1000:
            freed += len(m["content"]) - 1000
            m["content"] = m["content"][:1000] + "\n...[обрезано при сжатии контекста]"
    return freed // CHARS_PER_TOKEN


def compact(messages: list[dict]) -> str:
    """Сжимает историю на месте (список messages изменяется). Возвращает описание результата."""
    before = current_tokens(messages)
    cut = _find_cut(messages)
    if cut is None:
        freed = _shrink_tool_outputs(messages)
        _state["tokens"] = None
        return f"сводку строить не из чего, обрезаны длинные результаты инструментов (~{freed} токенов)"

    head, tail = messages[1:cut], messages[cut:]
    try:
        resp = chat([
            {"role": "system", "content": SUMMARY_SYSTEM},
            {"role": "user", "content": _transcript(head)},
        ])
        summary = (resp["choices"][0]["message"].get("content") or "").strip()
    except Exception as e:  # сжатие не должно ронять агента
        return f"не удалось сжать контекст: {e}"
    if not summary:
        return "модель вернула пустую сводку, история не изменена"

    messages[:] = [messages[0], {"role": "system", "content": f"{SUMMARY_PREFIX}\n{summary}"}] + tail
    _state["tokens"] = None
    after = estimate_tokens(messages)
    return f"{len(head)} сообщений свёрнуто в сводку, ~{before} -> ~{after} токенов"


def maybe_compact(messages: list[dict]) -> None:
    if current_tokens(messages) > CONTEXT_WINDOW * THRESHOLD:
        print("  [compaction] контекст близок к лимиту, сжимаю...")
        print(f"  [compaction] {compact(messages)}")
