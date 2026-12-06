"""Реестр нативных инструментов. MCP-инструменты позже добавятся сюда же."""
import json
from datetime import datetime

TOOLS: dict[str, dict] = {}


def tool(description: str, parameters: dict | None = None):
    def deco(fn):
        TOOLS[fn.__name__] = {
            "fn": fn,
            "schema": {
                "type": "function",
                "function": {
                    "name": fn.__name__,
                    "description": description,
                    "parameters": parameters or {"type": "object", "properties": {}},
                },
            },
        }
        return fn
    return deco


def specs() -> list[dict]:
    return [t["schema"] for t in TOOLS.values()]


def call(name: str, args: dict) -> str:
    if name not in TOOLS:
        return f"ERROR: неизвестный инструмент {name}"
    try:
        return str(TOOLS[name]["fn"](**args))
    except Exception as e:
        return f"ERROR: {type(e).__name__}: {e}"


@tool("Текущие дата и время на компьютере пользователя")
def get_time() -> str:
    return datetime.now().isoformat(timespec="seconds")
