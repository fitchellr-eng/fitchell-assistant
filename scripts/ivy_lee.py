#!/usr/bin/env python3
"""Локальный трекер метода Айви Ли (6 главных задач на день, 0 токенов).

Данные сохраняются в reminders/ivy_lee.json (в .gitignore) с правами 0600.
"""

from datetime import timedelta
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "reminders"
DATA_FILE = DATA_DIR / "ivy_lee.json"
MAX_TASKS = 6

sys.path.insert(0, str(Path(__file__).resolve().parent))
from logical_date import logical_today  # noqa: E402


def _secure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass


def _load() -> dict:
    if not DATA_FILE.exists():
        return {"days": {}}
    try:
        data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("days"), dict):
            return {"days": {}}
        return data
    except (json.JSONDecodeError, OSError):
        return {"days": {}}


def _save(data: dict) -> None:
    _secure_dir(DATA_DIR)
    tmp = DATA_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, DATA_FILE)
    try:
        os.chmod(DATA_FILE, 0o600)
    except OSError:
        pass


def _day_key(offset: int = 0) -> str:
    return (logical_today() + timedelta(days=offset)).isoformat()


def _format_day(day: str, tasks: list) -> str:
    lines = [f"Метод Айви Ли на {day} ({len(tasks)}/{MAX_TASKS}):"]
    if not tasks:
        lines.append("  Список пуст. Добавьте до 6 главных задач: add \"текст\"")
        return "\n".join(lines)
    for idx, item in enumerate(tasks, start=1):
        mark = "[x]" if item.get("done") else "[ ]"
        lines.append(f"  {idx}. {mark} {item.get('text', '')}")
    return "\n".join(lines)


def _usage() -> str:
    return (
        "Использование:\n"
        "  python3 scripts/ivy_lee.py show [today|tomorrow]\n"
        "  python3 scripts/ivy_lee.py add \"Задача\" [--tomorrow]\n"
        "  python3 scripts/ivy_lee.py done <номер>\n"
        "  python3 scripts/ivy_lee.py undo <номер>\n"
        "  python3 scripts/ivy_lee.py top <номер>\n"
        "  python3 scripts/ivy_lee.py remove <номер>\n"
        "  python3 scripts/ivy_lee.py carryover\n"
    )


def main() -> int:
    if len(sys.argv) < 2:
        cmd = "show"
    else:
        cmd = sys.argv[1].lower()

    data = _load()
    days = data["days"]
    today = _day_key(0)
    tomorrow = _day_key(1)

    if cmd == "show":
        target = tomorrow if len(sys.argv) > 2 and sys.argv[2].lower() == "tomorrow" else today
        print(_format_day(target, days.get(target, [])))
        return 0

    if cmd == "add":
        args = sys.argv[2:]
        use_tomorrow = "--tomorrow" in args
        text_parts = [a for a in args if a != "--tomorrow"]
        text = " ".join(text_parts).strip()
        if not text:
            print("Ошибка: укажите текст задачи.")
            return 1
        target = tomorrow if use_tomorrow else today
        tasks = list(days.get(target, []))
        if len(tasks) >= MAX_TASKS:
            print(f"Лимит метода Айви Ли: максимум {MAX_TASKS} задач на {target}.")
            print(_format_day(target, tasks))
            return 1
        tasks.append({"text": text, "done": False})
        days[target] = tasks
        _save(data)
        print(_format_day(target, tasks))
        return 0

    if cmd in ("done", "undo", "top", "remove"):
        if len(sys.argv) < 3 or not sys.argv[2].isdigit():
            print("Ошибка: укажите номер задачи (1..6).")
            return 1
        idx = int(sys.argv[2]) - 1
        tasks = list(days.get(today, []))
        if idx < 0 or idx >= len(tasks):
            print(f"Ошибка: задачи №{idx + 1} нет на {today}.")
            return 1
        if cmd == "done":
            tasks[idx]["done"] = True
        elif cmd == "undo":
            tasks[idx]["done"] = False
        elif cmd == "top":
            item = tasks.pop(idx)
            tasks.insert(0, item)
        elif cmd == "remove":
            tasks.pop(idx)
        days[today] = tasks
        _save(data)
        print(_format_day(today, tasks))
        return 0

    if cmd == "carryover":
        pending = [
            {"text": t.get("text", ""), "done": False}
            for t in days.get(today, [])
            if not t.get("done")
        ]
        if not pending:
            print(f"На {today} все задачи закрыты. Переносить нечего.")
            return 0
        target_tasks = list(days.get(tomorrow, []))
        existing_texts = {t.get("text", "") for t in target_tasks}
        added = 0
        skipped = 0
        for item in pending:
            if item["text"] in existing_texts:
                continue
            if len(target_tasks) >= MAX_TASKS:
                skipped += 1
                continue
            target_tasks.append(item)
            existing_texts.add(item["text"])
            added += 1
        days[tomorrow] = target_tasks
        _save(data)
        print(f"Перенесено на {tomorrow}: {added}." + (f" Не поместилось (лимит 6): {skipped}." if skipped else ""))
        print(_format_day(tomorrow, target_tasks))
        return 0

    print(_usage())
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
