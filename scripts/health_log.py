#!/usr/bin/env python3
"""Локальный журнал здоровья (0 токенов).

Все записи дописываются в health/diary.md (в .gitignore) с правами 0600.
Прошлые дни не перезаписываются.
"""

from datetime import datetime
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent.parent
HEALTH_DIR = ROOT / "health"
DIARY_FILE = HEALTH_DIR / "diary.md"

sys.path.insert(0, str(Path(__file__).resolve().parent))
from logical_date import logical_today  # noqa: E402

LABELS = {
    "weight": ("Вес", "кг"),
    "water": ("Вода", "мл"),
    "sleep": ("Сон", "ч"),
    "food": ("Питание", ""),
    "workout": ("Тренировка", ""),
    "note": ("Заметка", ""),
}


def _ensure_diary() -> None:
    HEALTH_DIR.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(HEALTH_DIR, 0o700)
    except OSError:
        pass
    if not DIARY_FILE.exists():
        DIARY_FILE.write_text("# Дневник здоровья\n\n", encoding="utf-8")
    try:
        os.chmod(DIARY_FILE, 0o600)
    except OSError:
        pass


def _append_entry(kind: str, value: str) -> str:
    _ensure_diary()
    day = logical_today().isoformat()
    now_hm = datetime.now().strftime("%H:%M")
    label, unit = LABELS[kind]
    clean_value = " ".join(value.replace("\r", " ").replace("\n", " ").split()).strip()
    if not clean_value:
        raise ValueError("Пустое значение записи.")
    if unit:
        num = clean_value.replace(",", ".")
        if not re.fullmatch(r"\d+(\.\d+)?", num):
            raise ValueError(f"Ожидалось число для поля «{label}».")
        entry = f"- [{now_hm}] {label}: {num} {unit}"
    else:
        entry = f"- [{now_hm}] {label}: {clean_value}"

    text = DIARY_FILE.read_text(encoding="utf-8")
    header = f"## {day}"
    if header not in text:
        sep = "\n" if text.endswith("\n") else "\n\n"
        text = f"{text}{sep}{header}\n{entry}\n"
    else:
        lines = text.splitlines()
        insert_at = len(lines)
        found = False
        for i, line in enumerate(lines):
            if line.strip() == header:
                found = True
                continue
            if found and line.startswith("## "):
                insert_at = i
                break
        lines.insert(insert_at, entry)
        text = "\n".join(lines).rstrip("\n") + "\n"

    DIARY_FILE.write_text(text, encoding="utf-8")
    try:
        os.chmod(DIARY_FILE, 0o600)
    except OSError:
        pass
    return f"Записано ({day}): {entry}"


def _read_day(day: str) -> str:
    if not DIARY_FILE.exists():
        return f"Записей за {day} пока нет."
    text = DIARY_FILE.read_text(encoding="utf-8")
    header = f"## {day}"
    lines = text.splitlines()
    out = []
    inside = False
    for line in lines:
        if line.strip() == header:
            inside = True
            out.append(line)
            continue
        if inside and line.startswith("## "):
            break
        if inside and line.strip():
            out.append(line)
    if not out:
        return f"Записей за {day} пока нет."
    return "\n".join(out)


def _usage() -> str:
    return (
        "Использование:\n"
        "  python3 scripts/health_log.py today\n"
        "  python3 scripts/health_log.py weight <кг>\n"
        "  python3 scripts/health_log.py water <мл>\n"
        "  python3 scripts/health_log.py sleep <часов>\n"
        "  python3 scripts/health_log.py food \"текст\"\n"
        "  python3 scripts/health_log.py workout \"текст\"\n"
        "  python3 scripts/health_log.py note \"текст\"\n"
    )


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1].lower() == "today":
        print(_read_day(logical_today().isoformat()))
        return 0
    cmd = sys.argv[1].lower()
    if cmd not in LABELS:
        print(_usage())
        return 1
    value = " ".join(sys.argv[2:]).strip()
    if not value:
        print(f"Ошибка: укажите значение для «{cmd}».")
        return 1
    try:
        print(_append_entry(cmd, value))
    except ValueError as exc:
        print(f"Ошибка: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
