"""Общее ядро для всех интерфейсов (CLI, Telegram, ...): регистрация инструментов,
подключение MCP и обработка одного сообщения над ОБЩЕЙ сессией из SQLite.

Сессия читается из базы перед каждым сообщением и записывается после него,
поэтому начатое в Telegram можно продолжить в CLI (и наоборот)."""
import importlib
import os

from . import compaction, context, memory
from .loop import run_turn

SESSION_ID = os.getenv("SESSION_ID", "main")

# Модули, которые регистрируют инструменты при импорте
TOOL_MODULES = [
    "fs_tools", "sandbox",                                            # ядро
    "web_search", "reminders", "calendar_tools", "ext_calendar", "github_tools",  # скиллы
]


def init() -> None:
    """Вызывать один раз при старте любого интерфейса."""
    for name in TOOL_MODULES:
        try:
            importlib.import_module(f".{name}", __package__)
        except ImportError as e:
            print(f"  [core] модуль {name} не загружен: {e}")
    from . import mcp_client
    mcp_client.connect_all()
    memory.backfill()


def fresh_system(make_system=None) -> dict:
    return {"role": "system", "content": (make_system or context.build_system_prompt)()}


def load(session_id: str = SESSION_ID, make_system=None) -> list[dict]:
    messages = memory.load_session(session_id)
    if messages:
        messages[0] = fresh_system(make_system)      # дата и профиль владельца актуальны
    else:
        messages = [fresh_system(make_system)]
    return messages


def reset(session_id: str = SESSION_ID, make_system=None) -> None:
    memory.save_session(session_id, [fresh_system(make_system)])


def process(text: str, session_id: str = SESSION_ID, turn=run_turn, make_system=None) -> str:
    """Один ход диалога. При ошибке история не сохраняется, то есть откатывается сама."""
    messages = load(session_id, make_system)
    compaction._state.update(tokens=None, n=0)       # история могла измениться из другого интерфейса
    messages.append({"role": "user", "content": text})
    try:
        answer = turn(messages)
    except Exception as e:
        return f"Ошибка: {e}"
    memory.save_session(session_id, messages)
    return answer
