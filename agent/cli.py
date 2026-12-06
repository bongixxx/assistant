from .loop import run_turn
from . import fs_tools, context, store  # noqa: F401  (регистрируют инструменты)
from . import calendar_tools, ext_calendar, github_tools, reminders, web_search  # noqa: F401


def main():
    print("Ассистент готов. Выход: /exit, /reset очищает историю.")
    while True:
        try:
            user = input("\nты> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not user:
            continue
        if user == "/exit":
            break
        if user == "/reset":
            store.clear()
            print("\nИстория очищена.")
            continue
        try:
            print("\nагент>", store.run_with_history(user, run_turn, context.build_system_prompt))
        except Exception as e:
            print(f"\nОшибка: {e}")


if __name__ == "__main__":
    main()
