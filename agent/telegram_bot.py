import json
import logging
import os
import sys
import time
import urllib.error
import urllib.request

from dotenv import load_dotenv

from . import calendar_tools, context, ext_calendar, fs_tools, github_tools, reminders, web_search
from .loop import run_turn

log = logging.getLogger("assistant.telegram")
LIMIT = 4000
MAX_HISTORY = 40
HELLO = "Ассистент на связи. Пишите как в обычном чате. /reset очищает историю."

histories: dict[int, list[dict]] = {}


class TelegramApi:
    def __init__(self, token: str, timeout: int = 40):
        self.base = f"https://api.telegram.org/bot{token}/"
        self.timeout = timeout

    def call(self, method: str, **params):
        req = urllib.request.Request(self.base + method, data=json.dumps(params).encode("utf-8"),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if not data.get("ok"):
            raise RuntimeError(f"Telegram: {data.get('description')}")
        return data["result"]

    def send(self, chat_id: int, text: str) -> None:
        for chunk in split_text(text):
            self.call("sendMessage", chat_id=chat_id, text=chunk)


def split_text(text: str, limit: int = LIMIT) -> list[str]:
    text = text or "(пустой ответ)"
    chunks = []
    while len(text) > limit:
        cut = text.rfind("\n", 0, limit)
        cut = cut if cut > limit // 2 else limit
        chunks.append(text[:cut])
        text = text[cut:].lstrip("\n")
    chunks.append(text)
    return chunks


def trim(messages: list[dict]) -> None:
    if len(messages) <= MAX_HISTORY + 1:
        return
    system, rest = messages[0], messages[1:][-MAX_HISTORY:]
    while rest and rest[0].get("role") != "user":
        rest.pop(0)
    messages[:] = [system] + rest


def reply_for(chat_id: int, text: str, turn=run_turn, make_system=context.build_system_prompt) -> str:
    messages = histories.get(chat_id)
    if messages is None:
        messages = histories[chat_id] = [{"role": "system", "content": make_system()}]
    before = len(messages)
    messages.append({"role": "user", "content": text})
    try:
        answer = turn(messages)
    except Exception as e:
        del messages[before:]
        return f"Ошибка: {e}"
    trim(messages)
    return answer


def handle_update(update: dict, api, owner_id: int | None, turn=run_turn, make_system=context.build_system_prompt) -> None:
    msg = update.get("message") or {}
    text = (msg.get("text") or "").strip()
    chat_id = (msg.get("chat") or {}).get("id")
    if not text or chat_id is None:
        return
    if owner_id is None:
        api.send(chat_id, f"Ваш chat id: {chat_id}. Впишите его в .env как TELEGRAM_OWNER_ID и перезапустите бота.")
        return
    if chat_id != owner_id:
        return
    if text in ("/start", "/help"):
        api.send(chat_id, HELLO)
    elif text == "/reset":
        histories.pop(chat_id, None)
        api.send(chat_id, "История очищена.")
    else:
        try:
            api.call("sendChatAction", chat_id=chat_id, action="typing")
        except Exception:
            pass
        api.send(chat_id, reply_for(chat_id, text, turn, make_system))


def main() -> None:
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    if not token:
        sys.exit("Не задан TELEGRAM_BOT_TOKEN в .env (токен выдаёт @BotFather)")
    owner = int(os.environ["TELEGRAM_OWNER_ID"]) if os.getenv("TELEGRAM_OWNER_ID") else None
    api = TelegramApi(token)
    if owner:
        reminders.ReminderWorker(lambda text, _row: api.send(owner, f"Напоминание: {text}")).start()
    print("=== Ассистент: Telegram-бот запущен, остановка Ctrl+C ===")
    offset = None
    while True:
        try:
            updates = api.call("getUpdates", offset=offset, timeout=30)
        except (urllib.error.URLError, TimeoutError, RuntimeError) as e:
            log.warning("getUpdates: %s", e)
            time.sleep(3)
            continue
        for upd in updates:
            offset = upd["update_id"] + 1
            try:
                handle_update(upd, api, owner)
            except Exception:
                log.exception("ошибка обработки сообщения")


if __name__ == "__main__":
    main()
