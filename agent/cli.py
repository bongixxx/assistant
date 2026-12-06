from . import compaction, core, memory, tools

HELP = "Команды: /exit, /context, /compact, /tools, /new (новый диалог)"


def main():
    core.init()
    print(f"  [memory] {memory.probe()}")
    n = len(memory.load_session(core.SESSION_ID))
    if n > 1:
        print(f"  [memory] общий диалог (CLI и Telegram): {n} сообщений, /new начинает заново")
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
            print(" ", compaction.stats(core.load()))
            continue
        if user == "/compact":
            messages = core.load()
            print(" ", compaction.compact(messages))
            memory.save_session(core.SESSION_ID, messages)
            continue
        if user == "/tools":
            print("  " + ", ".join(tools.TOOLS))
            continue
        if user == "/new":
            core.reset()
            print("  начат новый диалог (долговременная память сохранена)")
            continue
        print("\nагент>", core.process(user))


if __name__ == "__main__":
    main()
