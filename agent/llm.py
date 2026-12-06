"""Единственная точка вызова моделей: только через LLM-шлюз (LiteLLM Proxy)."""
import os
import httpx
from dotenv import load_dotenv

load_dotenv()

BASE = os.getenv("LLM_GATEWAY_URL", "http://localhost:4000")
KEY = os.getenv("LITELLM_MASTER_KEY", "")
MODEL = os.getenv("LLM_MODEL", "main")


def chat(messages: list[dict], tools: list[dict] | None = None, model: str | None = None) -> dict:
    payload = {"model": model or MODEL, "messages": messages}
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
    r = httpx.post(
        f"{BASE}/chat/completions",
        json=payload,
        headers={"Authorization": f"Bearer {KEY}"},
        timeout=120,
    )
    r.raise_for_status()
    return r.json()


def embed(texts: list[str], model: str = "embed") -> list[list[float]]:
    r = httpx.post(
        f"{BASE}/embeddings",
        json={"model": model, "input": texts},
        headers={"Authorization": f"Bearer {KEY}"},
        timeout=60,
    )
    r.raise_for_status()
    return [d["embedding"] for d in r.json()["data"]]
