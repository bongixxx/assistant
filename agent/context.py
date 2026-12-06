"""Сборка системного промпта: AGENTS.md и скиллы (SKILL.md)."""
import os
from pathlib import Path
from .tools import tool
from . import fs_tools
from datetime import datetime
from . import sandbox
from . import memory

DAYS = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]

SKILLS_DIR = Path(os.getenv("AGENT_SKILLS", "skills"))


def parse_frontmatter(text: str) -> tuple[dict, str]:
    """Разбор блока --- key: value --- в начале файла (без внешних библиотек)."""
    if not text.startswith("---"):
        return {}, text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text
    meta = {}
    for line in parts[1].splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip().strip("\"'")
    return meta, parts[2].lstrip("\n")


def scan_skills() -> dict[str, dict]:
    skills = {}
    if not SKILLS_DIR.is_dir():
        return skills
    for f in sorted(SKILLS_DIR.glob("*/SKILL.md")):
        meta, body = parse_frontmatter(f.read_text(encoding="utf-8"))
        name = meta.get("name") or f.parent.name
        skills[name] = {
            "description": meta.get("description", ""),
            "path": f,
            "body": body,
        }
    return skills


def build_system_prompt() -> str:
    parts = []
    root = Path("AGENTS.md")
    if root.is_file():
        parts.append(root.read_text(encoding="utf-8"))
    ws = fs_tools.root_agents_md()
    if ws:
        parts.append(ws)

    skills = scan_skills()
    if skills:
        lines = [f"- {n}: {s['description']}" for n, s in skills.items()]
        parts.append(
            "# Доступные скиллы\n"
            "Если задача подходит под описание скилла, сначала вызови load_skill(name) "
            "и действуй по его инструкции.\n" + "\n".join(lines)
        )
        now = datetime.now()
    parts.append(
        f"# Текущая дата\nСегодня {now:%Y-%m-%d}, {DAYS[now.weekday()]}, время {now:%H:%M}. "
        "Относительные даты («в пятницу», «завтра») считай от этой даты."
    )
    parts.append(memory.prompt_section())
    parts.append(sandbox.env_description())
    return "\n\n".join(parts)


@tool(
    "Загрузить полную инструкцию скилла по его имени из списка доступных скиллов.",
    {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
)
def load_skill(name: str) -> str:
    skills = scan_skills()
    if name not in skills:
        return f"ERROR: скилл не найден. Доступны: {', '.join(skills) or 'нет'}"
    s = skills[name]
    folder = s["path"].parent
    extra = [p.name for p in folder.iterdir() if p.name != "SKILL.md"]
    tail = f"\n\n[Файлы скилла в {folder}: {', '.join(extra)}]" if extra else ""
    return s["body"] + tail
