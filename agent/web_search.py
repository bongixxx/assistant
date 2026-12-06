import html
import json
import os
import re
import urllib.parse
import urllib.request
from html.parser import HTMLParser

from .tools import tool

UA = "Mozilla/5.0 (compatible; assistant/1.0)"


def _http(url: str, data: bytes | None = None, headers: dict | None = None, timeout: int = 20) -> str:
    req = urllib.request.Request(url, data=data, headers={"User-Agent": UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _tavily(query: str, n: int, key: str) -> list[dict]:
    body = json.dumps({"api_key": key, "query": query, "max_results": n}).encode()
    data = json.loads(_http("https://api.tavily.com/search", body, {"Content-Type": "application/json"}))
    return [{"title": r.get("title", ""), "url": r.get("url", ""), "snippet": r.get("content", "")}
            for r in data.get("results", [])]


def _strip(s: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", s)).strip()


def parse_duckduckgo(page: str, n: int) -> list[dict]:
    results = []
    links = re.findall(r'<a[^>]*class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', page, re.S)
    snippets = re.findall(r'<a[^>]*class="result__snippet"[^>]*>(.*?)</a>', page, re.S)
    for i, (href, title) in enumerate(links[:n]):
        href = html.unescape(href)
        if "uddg=" in href:
            href = urllib.parse.unquote(href.split("uddg=")[1].split("&")[0])
        elif href.startswith("//"):
            href = "https:" + href
        results.append({"title": _strip(title), "url": href,
                        "snippet": _strip(snippets[i]) if i < len(snippets) else ""})
    return results


@tool(
    "Поиск информации в интернете: погода, новости, факты. Возвращает заголовки, ссылки и краткие описания.",
    {"type": "object", "properties": {
        "query": {"type": "string", "description": "поисковый запрос"},
        "max_results": {"type": "integer", "description": "сколько результатов, по умолчанию 5"},
    }, "required": ["query"]},
)
def web_search(query: str, max_results: int = 5) -> str:
    n = max(1, min(int(max_results), 10))
    try:
        key = os.getenv("TAVILY_API_KEY")
        if key:
            items = _tavily(query, n, key)
        else:
            items = parse_duckduckgo(_http("https://html.duckduckgo.com/html/?q=" + urllib.parse.quote(query)), n)
    except Exception as err:
        return f"ERROR: поиск не удался: {err}"
    if not items:
        return "Ничего не найдено"
    return "\n\n".join(f"{i}. {r['title']}\n{r['url']}\n{r['snippet']}" for i, r in enumerate(items, 1))


class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "head"}

    def __init__(self):
        super().__init__()
        self.parts: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip:
            self.skip -= 1
        if tag in ("p", "div", "br", "li", "h1", "h2", "h3", "tr"):
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip and data.strip():
            self.parts.append(data.strip() + " ")


def page_text(page: str) -> str:
    p = _Text()
    p.feed(page)
    return re.sub(r"\n\s*\n+", "\n", "".join(p.parts)).strip()


@tool(
    "Загрузить веб-страницу и вернуть её текст. Используй после web_search, чтобы прочитать нужный результат.",
    {"type": "object", "properties": {
        "url": {"type": "string"},
        "max_chars": {"type": "integer", "description": "максимум символов, по умолчанию 6000"},
    }, "required": ["url"]},
)
def fetch_page(url: str, max_chars: int = 6000) -> str:
    if not url.startswith(("http://", "https://")):
        return "ERROR: нужна ссылка, начинающаяся с http:// или https://"
    try:
        text = page_text(_http(url))
    except Exception as err:
        return f"ERROR: не удалось открыть страницу: {err}"
    limit = max(500, min(int(max_chars), 20000))
    return text[:limit] + (f"\n...[обрезано, всего {len(text)} символов]" if len(text) > limit else "")
