"""Этап 5: собственный MCP-клиент (транспорт stdio, без библиотек).

Протокол: JSON-RPC 2.0, одно сообщение на строку.
  initialize -> notifications/initialized -> tools/list -> tools/call
Инструменты MCP-серверов регистрируются в общем реестре tools.TOOLS
под именами <сервер>__<инструмент>, поэтому агент вызывает их так же, как нативные.
"""
import atexit
import collections
import json
import os
import queue
import re
import shutil
import subprocess
import threading
from pathlib import Path

from dotenv import load_dotenv

from . import tools

load_dotenv()

CONFIG_PATH = Path(os.getenv("MCP_CONFIG", "mcp_servers.json"))
PROTOCOL_VERSION = "2025-06-18"
MAX_RESULT_CHARS = 12000

_servers: dict[str, "MCPServer"] = {}


class MCPServer:
    def __init__(self, name: str, command: str, args: list[str], env: dict[str, str]):
        self.name = name
        self.proc = subprocess.Popen(
            [shutil.which(command) or command, *args],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
            env={**os.environ, **env},
        )
        self._pending: dict[int, queue.Queue] = {}
        self._lock = threading.Lock()
        self._next_id = 1
        self.closed = False
        self.stderr_tail = collections.deque(maxlen=15)
        self.tool_specs: list[dict] = []
        threading.Thread(target=self._read_stdout, daemon=True).start()
        threading.Thread(target=self._read_stderr, daemon=True).start()

    # --- низкий уровень -------------------------------------------------
    def _send(self, msg: dict) -> None:
        with self._lock:
            self.proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
            self.proc.stdin.flush()

    def _read_stderr(self) -> None:
        for line in self.proc.stderr:
            self.stderr_tail.append(line.rstrip())

    def _read_stdout(self) -> None:
        for line in self.proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue  # сервер может писать в stdout не-JSON (логи)
            if "method" in msg and "id" in msg:      # запрос от сервера к клиенту
                try:
                    if msg["method"] == "ping":
                        self._send({"jsonrpc": "2.0", "id": msg["id"], "result": {}})
                    else:
                        self._send({"jsonrpc": "2.0", "id": msg["id"],
                                    "error": {"code": -32601, "message": "Method not found"}})
                except Exception:
                    pass
            elif "id" in msg:                         # ответ на наш запрос
                q = self._pending.get(msg["id"])
                if q:
                    q.put(msg)
            # уведомления от сервера (без id) игнорируем
        self.closed = True
        for q in list(self._pending.values()):        # процесс завершился: будим ждущих
            q.put({"error": {"message": "сервер завершил работу"}})

    def request(self, method: str, params: dict | None = None, timeout: float = 60):
        with self._lock:
            rid = self._next_id
            self._next_id += 1
        q: queue.Queue = queue.Queue()
        self._pending[rid] = q
        try:
            self._send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}})
            try:
                msg = q.get(timeout=timeout)
            except queue.Empty:
                raise TimeoutError(f"{method}: нет ответа за {timeout} с")
        finally:
            self._pending.pop(rid, None)
        if "error" in msg:
            err = msg["error"]
            tail = "\n".join(self.stderr_tail)
            raise RuntimeError(f"{err.get('message', err)}" + (f"\n{tail}" if self.closed and tail else ""))
        return msg.get("result", {})

    def notify(self, method: str, params: dict | None = None) -> None:
        msg = {"jsonrpc": "2.0", "method": method}
        if params:
            msg["params"] = params
        self._send(msg)

    # --- протокол MCP -----------------------------------------------------
    def start(self, init_timeout: float = 180) -> None:
        self.request("initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "personal-assistant", "version": "0.1"},
        }, timeout=init_timeout)                      # первый запуск docker может качать образ
        self.notify("notifications/initialized")
        cursor = None
        while True:
            res = self.request("tools/list", {"cursor": cursor} if cursor else {}, timeout=60)
            self.tool_specs += res.get("tools", [])
            cursor = res.get("nextCursor")
            if not cursor:
                break

    def call_tool(self, name: str, arguments: dict) -> str:
        res = self.request("tools/call", {"name": name, "arguments": arguments}, timeout=120)
        parts = []
        for c in res.get("content", []):
            parts.append(c.get("text", "") if c.get("type") == "text" else f"[{c.get('type')}]")
        text = "\n".join(parts) or json.dumps(res.get("structuredContent", ""), ensure_ascii=False)
        if len(text) > MAX_RESULT_CHARS:
            text = text[:MAX_RESULT_CHARS] + "\n...[результат обрезан]"
        return ("ERROR: " + text) if res.get("isError") else text

    def close(self) -> None:
        try:
            self.proc.stdin.close()                   # штатное завершение stdio-сервера
            self.proc.wait(timeout=3)
        except Exception:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=3)
            except Exception:
                self.proc.kill()


# --- подключение к агенту -------------------------------------------------
def _expand(value: str) -> str:
    return re.sub(r"\$\{(\w+)\}", lambda m: os.getenv(m.group(1), ""), value)


def _register(server: MCPServer) -> int:
    for spec in server.tool_specs:
        real_name = spec["name"]
        local_name = re.sub(r"[^a-zA-Z0-9_-]", "_", f"{server.name}__{real_name}")[:64]
        schema = spec.get("inputSchema") or {"type": "object", "properties": {}}
        schema.setdefault("type", "object")
        schema.setdefault("properties", {})
        desc = f"[MCP:{server.name}] {spec.get('description', '')}"[:600]

        def fn(_srv=server, _name=real_name, **kwargs):
            return _srv.call_tool(_name, kwargs)

        tools.TOOLS[local_name] = {
            "fn": fn,
            "schema": {"type": "function",
                       "function": {"name": local_name, "description": desc, "parameters": schema}},
        }
    return len(server.tool_specs)


def connect_all() -> None:
    """Читает mcp_servers.json, запускает серверы и добавляет их инструменты агенту."""
    if not CONFIG_PATH.is_file():
        return
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8")).get("mcpServers", {})
    for name, cfg in config.items():
        env = {k: _expand(v) for k, v in cfg.get("env", {}).items()}
        missing = [k for k, v in env.items() if not v and "${" in cfg["env"][k]]
        if missing:
            print(f"  [mcp] {name}: пропущен, не заданы переменные в .env: {', '.join(missing)}")
            continue
        print(f"  [mcp] {name}: подключаюсь (первый запуск может скачивать образ)...")
        try:
            server = MCPServer(name, cfg["command"], [_expand(a) for a in cfg.get("args", [])], env)
            server.start()
            _servers[name] = server
            print(f"  [mcp] {name}: подключено, инструментов: {_register(server)}")
        except Exception as e:
            print(f"  [mcp] {name}: ошибка подключения: {e}")


def shutdown() -> None:
    for s in _servers.values():
        s.close()
    _servers.clear()


atexit.register(shutdown)
