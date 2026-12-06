import base64
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

from .tools import tool

API = "https://api.github.com"


def _request(method: str, path: str, body: dict | None = None):
    token = os.getenv("GITHUB_TOKEN")
    if not token:
        raise RuntimeError("не задан GITHUB_TOKEN в .env")
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "assistant/1.0",
    }
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(API + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(f"GitHub вернул {e.code}: {detail}") from None


def _check_repo(repo: str) -> str:
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        raise ValueError("репозиторий нужно указывать как владелец/название, например bongixxx/assistant")
    return repo


@tool(
    "Список репозиториев пользователя на GitHub, сначала недавно обновлённые.",
    {"type": "object", "properties": {
        "limit": {"type": "integer", "description": "сколько показать, по умолчанию 20"},
    }},
)
def github_list_repos(limit: int = 20) -> str:
    n = max(1, min(int(limit), 50))
    repos = _request("GET", f"/user/repos?per_page={n}&sort=updated")
    if not repos:
        return "Репозиториев нет"
    return "\n".join(f"{r['full_name']} ({'приватный' if r['private'] else 'публичный'})"
                     + (f" - {r['description']}" if r.get("description") else "") for r in repos)


@tool(
    "Список задач (issues) репозитория GitHub.",
    {"type": "object", "properties": {
        "repo": {"type": "string", "description": "владелец/название, например bongixxx/assistant"},
        "state": {"type": "string", "enum": ["open", "closed", "all"]},
        "limit": {"type": "integer"},
    }, "required": ["repo"]},
)
def github_list_issues(repo: str, state: str = "open", limit: int = 20) -> str:
    repo = _check_repo(repo)
    n = max(1, min(int(limit), 50))
    items = _request("GET", f"/repos/{repo}/issues?state={urllib.parse.quote(state)}&per_page={n}")
    issues = [i for i in items if "pull_request" not in i]
    if not issues:
        return "Задач нет"
    return "\n".join(f"#{i['number']} [{i['state']}] {i['title']}"
                     + (f" ({', '.join(l['name'] for l in i['labels'])})" if i["labels"] else "") for i in issues)


@tool(
    "Список pull request репозитория GitHub.",
    {"type": "object", "properties": {
        "repo": {"type": "string", "description": "владелец/название"},
        "state": {"type": "string", "enum": ["open", "closed", "all"]},
    }, "required": ["repo"]},
)
def github_list_pulls(repo: str, state: str = "open") -> str:
    repo = _check_repo(repo)
    items = _request("GET", f"/repos/{repo}/pulls?state={urllib.parse.quote(state)}&per_page=20")
    if not items:
        return "Pull request нет"
    return "\n".join(f"#{p['number']} [{p['state']}] {p['title']} ({p['head']['ref']} -> {p['base']['ref']})"
                     for p in items)


@tool(
    "Прочитать файл или показать содержимое папки в репозитории GitHub.",
    {"type": "object", "properties": {
        "repo": {"type": "string", "description": "владелец/название"},
        "path": {"type": "string", "description": "путь внутри репозитория, пустой для корня"},
        "ref": {"type": "string", "description": "ветка, необязательно"},
    }, "required": ["repo"]},
)
def github_read_file(repo: str, path: str = "", ref: str = "") -> str:
    repo = _check_repo(repo)
    query = f"?ref={urllib.parse.quote(ref)}" if ref else ""
    data = _request("GET", f"/repos/{repo}/contents/{urllib.parse.quote(path.strip('/'))}{query}")
    if isinstance(data, list):
        return "\n".join(f"{x['name']}{'/' if x['type'] == 'dir' else ''}" for x in data)
    if data.get("encoding") != "base64":
        return "ERROR: этот файл нельзя прочитать как текст"
    text = base64.b64decode(data["content"]).decode("utf-8", errors="replace")
    limit = 8000
    return text[:limit] + (f"\n...[обрезано, всего {len(text)} символов]" if len(text) > limit else "")


@tool(
    "Создать задачу (issue) в репозитории GitHub. Вызывай только по прямой просьбе пользователя.",
    {"type": "object", "properties": {
        "repo": {"type": "string", "description": "владелец/название"},
        "title": {"type": "string"},
        "body": {"type": "string", "description": "описание, необязательно"},
    }, "required": ["repo", "title"]},
)
def github_create_issue(repo: str, title: str, body: str = "") -> str:
    repo = _check_repo(repo)
    issue = _request("POST", f"/repos/{repo}/issues", {"title": title, "body": body})
    return f"Задача #{issue['number']} создана: {issue['html_url']}"
