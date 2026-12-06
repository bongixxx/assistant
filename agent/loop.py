"""Базовый цикл агента с нативным tool calling и контролем контекста."""
import json
from . import tools
from .compaction import maybe_compact, record_usage
from .llm import chat

MAX_STEPS = 15


def run_turn(messages: list[dict]) -> str:
    """Принимает историю, дописывает в неё ответы/вызовы, возвращает финальный текст."""
    for _ in range(MAX_STEPS):
        maybe_compact(messages)                       # сжимаем, если подошли к лимиту окна
        resp = chat(messages, tools.specs())
        record_usage(len(messages), (resp.get("usage") or {}).get("prompt_tokens"))
        msg = resp["choices"][0]["message"]

        clean = {"role": "assistant", "content": msg.get("content") or ""}
        if msg.get("tool_calls"):
            clean["tool_calls"] = msg["tool_calls"]
        messages.append(clean)

        calls = msg.get("tool_calls")
        if not calls:
            return clean["content"]

        for c in calls:
            name = c["function"]["name"]
            try:
                args = json.loads(c["function"]["arguments"] or "{}")
            except json.JSONDecodeError:
                args = {}
            print(f"  [tool] {name}({args})")
            out = tools.call(name, args)
            messages.append({"role": "tool", "tool_call_id": c["id"], "content": out})
    return "Достигнут лимит шагов цикла."
