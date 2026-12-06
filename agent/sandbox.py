"""Этап 3: shell-команды и песочница.

run_shell      - команды bash внутри изолированного Docker-контейнера (основной путь).
run_host_shell - команды в нативной оболочке хоста (PowerShell 7 / bash / zsh);
                 выключен по умолчанию, включается AGENT_ALLOW_HOST_SHELL=1,
                 каждая команда подтверждается человеком.
"""
import os
import platform
import shutil
import subprocess

from .tools import tool
from .fs_tools import WORKSPACE

CONTAINER = os.getenv("SANDBOX_CONTAINER", "agent-sandbox")
IMAGE = os.getenv("SANDBOX_IMAGE", "python:3.12-slim")
TIMEOUT = int(os.getenv("SHELL_TIMEOUT", "60"))
MAX_OUT = 8000
HOST_SHELL_ENABLED = os.getenv("AGENT_ALLOW_HOST_SHELL") == "1"


def _run(cmd: list[str], timeout: int, cwd: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=timeout, cwd=cwd, stdin=subprocess.DEVNULL,
    )


def _truncate(text: str) -> str:
    if len(text) <= MAX_OUT:
        return text
    half = MAX_OUT // 2
    return text[:half] + f"\n...[вывод обрезан: {len(text) - MAX_OUT} символов]...\n" + text[-half:]


def _format(rc: int, out: str, err: str) -> str:
    parts = [f"exit_code: {rc}"]
    if out.strip():
        parts.append("stdout:\n" + out.rstrip())
    if err.strip():
        parts.append("stderr:\n" + err.rstrip())
    return _truncate("\n".join(parts))


def ensure_sandbox() -> None:
    """Поднимает контейнер-песочницу, если он ещё не запущен."""
    if not shutil.which("docker"):
        raise RuntimeError("docker не найден. Запусти Docker Desktop.")
    r = _run(["docker", "inspect", "-f", "{{.State.Running}}", CONTAINER], 20)
    if r.returncode == 0:
        if r.stdout.strip() == "true":
            return
        s = _run(["docker", "start", CONTAINER], 30)
        if s.returncode != 0:
            raise RuntimeError(f"не удалось запустить песочницу: {s.stderr.strip()}")
        return
    # первый запуск: образ может скачиваться несколько минут
    c = _run([
        "docker", "run", "-d", "--name", CONTAINER,
        "--memory", "512m", "--cpus", "1", "--pids-limit", "256",
        "-v", f"{WORKSPACE}:/workspace", "-w", "/workspace",
        IMAGE, "sleep", "infinity",
    ], 600)
    if c.returncode != 0:
        raise RuntimeError(f"не удалось создать песочницу: {c.stderr.strip()}")


@tool(
    "Выполнить bash-команду в изолированном Linux-контейнере (Python 3.12). "
    "Рабочая папка /workspace соответствует папке workspace/ проекта. "
    "Используй для запуска кода, pip install, grep, git и т.д. Интерактивные команды не поддерживаются.",
    {"type": "object", "properties": {
        "command": {"type": "string", "description": "команда bash"},
        "timeout": {"type": "integer", "description": "лимит в секундах (по умолчанию 60, максимум 300)"},
    }, "required": ["command"]},
)
def run_shell(command: str, timeout: int | None = None) -> str:
    t = min(max(timeout or TIMEOUT, 1), 300)
    try:
        ensure_sandbox()
        r = _run(
            ["docker", "exec", "-w", "/workspace", CONTAINER,
             "timeout", "-k", "5", str(t), "bash", "-c", command],
            t + 20,
        )
    except subprocess.TimeoutExpired:
        return f"ERROR: команда превысила лимит {t} с"
    except RuntimeError as e:
        return f"ERROR: {e}"
    if r.returncode == 124:
        return f"ERROR: команда прервана по таймауту {t} с\n" + _format(r.returncode, r.stdout, r.stderr)
    return _format(r.returncode, r.stdout, r.stderr)


def host_shell_argv(command: str) -> tuple[list[str], str]:
    """Нативная оболочка хоста: PowerShell 7+ на Windows, zsh на macOS, bash на Linux."""
    system = platform.system()
    if system == "Windows":
        pwsh = shutil.which("pwsh")
        if pwsh:
            return [pwsh, "-NoProfile", "-NonInteractive", "-Command", command], "PowerShell 7+"
        ps = shutil.which("powershell")
        if ps:
            return [ps, "-NoProfile", "-NonInteractive", "-Command", command], "Windows PowerShell 5.1 (pwsh 7 не найден)"
        raise RuntimeError("PowerShell не найден")
    if system == "Darwin":
        return ["/bin/zsh", "-c", command], "zsh (macOS)"
    return ["/bin/bash", "-c", command], "bash (Linux)"


def run_host_shell(command: str) -> str:
    print(f"\n  [host shell] агент хочет выполнить на ТВОЁМ компьютере:\n    {command}")
    if input("  разрешить? [y/N] ").strip().lower() != "y":
        return "ERROR: пользователь отклонил команду"
    try:
        argv, shell_name = host_shell_argv(command)
        r = _run(argv, TIMEOUT, cwd=str(WORKSPACE))
    except subprocess.TimeoutExpired:
        return f"ERROR: команда превысила лимит {TIMEOUT} с"
    except RuntimeError as e:
        return f"ERROR: {e}"
    return f"shell: {shell_name}\n" + _format(r.returncode, r.stdout, r.stderr)


if HOST_SHELL_ENABLED:
    tool(
        "Выполнить команду в нативной оболочке компьютера пользователя "
        "(PowerShell 7 на Windows, bash на Linux, zsh на macOS) в папке workspace. "
        "Каждая команда требует подтверждения пользователя. Используй только если нужны "
        "возможности ОС, которых нет в песочнице.",
        {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]},
    )(run_host_shell)


def env_description() -> str:
    text = (
        f"# Окружение\nХост-ОС: {platform.system()}. Файловые инструменты (read_file, write_file, ...) "
        "работают в папке workspace/. run_shell выполняет bash в изолированном Linux-контейнере с Python 3.12, "
        "где workspace/ смонтирована как /workspace. Запускай код и команды через run_shell, "
        "пути указывай относительно /workspace."
    )
    if HOST_SHELL_ENABLED:
        text += " run_host_shell запускает команду на компьютере пользователя и требует его подтверждения."
    return text
