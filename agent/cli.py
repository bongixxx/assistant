from .loop import run_turn
from . import fs_tools, context  # noqa: F401  (регистрируют инструменты)


def main():
    messages = [{"role": "system", "content": context.build_system_prompt()}]
    print("Ассистент готов. Выход: /exit")
    while True:
        try:
            user = input("\nты> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not user:
            continue
        if user == "/exit":
            break
        messages.append({"role": "user", "content": user})
        print("\nагент>", run_turn(messages))


if __name__ == "__main__":
    main()
