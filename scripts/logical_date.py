#!/usr/bin/env python3
"""Логическая дата: новый день начинается в заданный час (по умолчанию 06:00).

Записи с 00:00 до 05:59 относятся к предыдущему дню, чтобы поздний ужин,
сон или итоги дня не «перепрыгивали» на завтра.
"""

from datetime import datetime, timedelta
import os
import sys

DEFAULT_START_HOUR = 6


def logical_today(start_hour: int = DEFAULT_START_HOUR) -> datetime.date:
    now = datetime.now()
    if now.hour < start_hour:
        return (now - timedelta(days=1)).date()
    return now.date()


def main() -> int:
    raw = os.environ.get("DAY_START_HOUR", str(DEFAULT_START_HOUR))
    try:
        start_hour = max(0, min(12, int(raw)))
    except ValueError:
        start_hour = DEFAULT_START_HOUR

    day = logical_today(start_hour)
    mode = sys.argv[1] if len(sys.argv) > 1 else "iso"
    if mode == "ru":
        print(day.strftime("%d.%m.%Y"))
    else:
        print(day.isoformat())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
