from .loop import run_turn
from . import fs_tools, sandbox, compaction, mcp_client, tools, memory  # noqa: F401
from . import context

SESSION_ID = "main"   # общая сессия: в Telegram можно будет продолжить то же самое
HELP = "Команды: /exit, /context, /compact, /tools, /new (новый диалог)"


def fresh_system() -> dict:
    return {"role": "system", "content": context.build_system_prompt()}


def main():
    mcp_client.connect_all()
    memory.backfill()
    print(f"  [memory] {memory.probe()}")

    messages = memory.load_session(SESSION_ID)
    if messages:
        messages[0] = fresh_system()                 # дата и профиль владельца актуальны на сегодня
        print(f"  [memory] восстановлен прошлый диалог: {len(messages)} сообщений (/new, чтобы начать заново)")
    else:
        messages = [fresh_system()]

    print("Ассистент готов.", HELP)
    while True:
        try:
            user = input("\nты> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not user:
            continue
        if user == "/exit":
            break
        if user == "/context":
            print(" ", compaction.stats(messages))
            continue
        if user == "/compact":
            print(" ", compaction.compact(messages))
            memory.save_session(SESSION_ID, messages)
            continue
        if user == "/tools":
            print("  " + ", ".join(tools.TOOLS))
            continue
        if user == "/new":
            messages[:] = [fresh_system()]
            memory.save_session(SESSION_ID, messages)
            print("  начат новый диалог (долговременная память сохранена)")
            continue

        snapshot = list(messages)
        messages.append({"role": "user", "content": user})
        try:
            print("\nагент>", run_turn(messages))
        except Exception as e:                        # ошибка шлюза не должна ломать историю и ронять агента
            messages[:] = snapshot
            print(f"\n  [ошибка] {e}\n  сообщение не обработано, попробуй ещё раз")
            continue
        memory.save_session(SESSION_ID, messages)


if __name__ == "__main__":
    main()
