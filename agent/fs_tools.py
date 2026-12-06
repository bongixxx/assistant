"""Файловые инструменты. Работают только внутри рабочей папки (workspace/).
Иерархический AGENTS.md: при обращении к папке агент получает AGENTS.md
всех папок от корня workspace до неё (каждый файл отдаётся один раз)."""
import os
from pathlib import Path
from .tools import tool

WORKSPACE = Path(os.getenv("AGENT_WORKSPACE", "workspace")).resolve()
WORKSPACE.mkdir(parents=True, exist_ok=True)

MAX_CHARS = 20000
_loaded_agents: set[Path] = set()


def _safe(path: str) -> Path:
    p = (WORKSPACE / path).resolve()
    if p != WORKSPACE and WORKSPACE not in p.parents:
        raise ValueError("путь вне рабочей папки запрещён")
    return p


def _new_agents_md(p: Path) -> str:
    """AGENTS.md от корня workspace до папки p, которые ещё не отдавались."""
    d = p if p.is_dir() else p.parent
    chain = []
    while True:
        chain.append(d)
        if d == WORKSPACE:
            break
        d = d.parent
    parts = []
    for d in reversed(chain):
        f = d / "AGENTS.md"
        if f.is_file() and f not in _loaded_agents:
            _loaded_agents.add(f)
            rel = f.relative_to(WORKSPACE)
            parts.append(f"[Инструкции {rel}]\n{f.read_text(encoding='utf-8')}")
    return "\n\n".join(parts)


def root_agents_md() -> str:
    """Корневой AGENTS.md рабочей папки (для системного промпта)."""
    return _new_agents_md(WORKSPACE)


def _with_agents(p: Path, text: str) -> str:
    extra = _new_agents_md(p)
    return f"{extra}\n\n---\n{text}" if extra else text


@tool(
    "Прочитать текстовый файл из рабочей папки. Возвращает строки с номерами.",
    {"type": "object", "properties": {
        "path": {"type": "string", "description": "путь относительно рабочей папки"},
        "start_line": {"type": "integer", "description": "с какой строки (с 1)"},
        "end_line": {"type": "integer", "description": "по какую строку включительно"},
    }, "required": ["path"]},
)
def read_file(path: str, start_line: int = 1, end_line: int | None = None) -> str:
    p = _safe(path)
    if not p.is_file():
        return f"ERROR: файл не найден: {path}"
    lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    start = max(start_line, 1)
    end = end_line or len(lines)
    chunk = [f"{i}\t{l}" for i, l in enumerate(lines[start - 1:end], start)]
    text = "\n".join(chunk)
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS] + "\n...[обрезано, читай по диапазону строк]"
    return _with_agents(p, text or "(пустой файл)")


@tool(
    "Создать файл или полностью перезаписать его. Папки создаются автоматически.",
    {"type": "object", "properties": {
        "path": {"type": "string"},
        "content": {"type": "string"},
    }, "required": ["path", "content"]},
)
def write_file(path: str, content: str) -> str:
    p = _safe(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    return f"OK: записано {len(content)} символов в {path}"


@tool(
    "Отредактировать файл: заменить фрагмент old на new. old должен встречаться в файле ровно один раз.",
    {"type": "object", "properties": {
        "path": {"type": "string"},
        "old": {"type": "string", "description": "точный заменяемый текст"},
        "new": {"type": "string", "description": "новый текст"},
    }, "required": ["path", "old", "new"]},
)
def edit_file(path: str, old: str, new: str) -> str:
    p = _safe(path)
    if not p.is_file():
        return f"ERROR: файл не найден: {path}"
    text = p.read_text(encoding="utf-8")
    n = text.count(old)
    if n == 0:
        return "ERROR: фрагмент old не найден. Перечитай файл и скопируй текст точно."
    if n > 1:
        return f"ERROR: фрагмент old встречается {n} раз. Добавь контекста, чтобы он был уникальным."
    p.write_text(text.replace(old, new, 1), encoding="utf-8")
    return f"OK: {path} изменён"


@tool(
    "Список файлов и папок в одной директории (не рекурсивно).",
    {"type": "object", "properties": {
        "path": {"type": "string", "description": "папка, по умолчанию корень"},
    }},
)
def list_dir(path: str = ".") -> str:
    p = _safe(path)
    if not p.is_dir():
        return f"ERROR: папка не найдена: {path}"
    items = sorted(p.iterdir(), key=lambda x: (x.is_file(), x.name.lower()))
    out = [f"{x.name}/" if x.is_dir() else x.name for x in items]
    return _with_agents(p, "\n".join(out) or "(пусто)")


@tool(
    "Дерево каталога с вложенными папками (иерархическое чтение структуры).",
    {"type": "object", "properties": {
        "path": {"type": "string"},
        "depth": {"type": "integer", "description": "глубина, по умолчанию 3"},
    }},
)
def tree(path: str = ".", depth: int = 3) -> str:
    root = _safe(path)
    if not root.is_dir():
        return f"ERROR: папка не найдена: {path}"
    lines = [f"{root.name or '.'}/"]
    skip = {".git", "__pycache__", "node_modules", ".venv"}

    def walk(d: Path, prefix: str, level: int):
        if level > depth:
            return
        items = sorted((x for x in d.iterdir() if x.name not in skip),
                       key=lambda x: (x.is_file(), x.name.lower()))
        for i, x in enumerate(items):
            last = i == len(items) - 1
            lines.append(f"{prefix}{'└── ' if last else '├── '}{x.name}{'/' if x.is_dir() else ''}")
            if x.is_dir():
                walk(x, prefix + ("    " if last else "│   "), level + 1)

    walk(root, "", 1)
    return _with_agents(root, "\n".join(lines[:300]))
