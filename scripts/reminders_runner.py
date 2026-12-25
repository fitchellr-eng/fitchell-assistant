#!/usr/bin/env python3
"""Локальный планировщик напоминаний (0 токенов).

Читает reminders/schedule.json, уважает тихие часы, собирает сводку
по методу Айви Ли или журналу здоровья и отправляет в Telegram владельцу
(если передан флаг --send и заполнен telegram-bot/config.json).
Отмечает задачу отправленной только после реального подтверждения доставки.
"""

from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
from urllib import request

ROOT = Path(__file__).resolve().parent.parent
REM_DIR = ROOT / "reminders"
SCHEDULE_FILE = REM_DIR / "schedule.json"
STATE_FILE = REM_DIR / "reminders_state.json"
BOT_CONFIG = ROOT / "telegram-bot" / "config.json"

sys.path.insert(0, str(Path(__file__).resolve().parent))
from logical_date import logical_today  # noqa: E402


def _chmod(path: Path, is_dir: bool = False) -> None:
    try:
        os.chmod(path, 0o700 if is_dir else 0o600)
    except OSError:
        pass


def _parse_hhmm(raw: str) -> int:
    hh, mm = (raw or "00:00").strip().split(":")[:2]
    return int(hh) * 60 + int(mm)


def _in_quiet_hours(now_min: int, quiet: dict) -> bool:
    if not quiet:
        return False
    start = _parse_hhmm(quiet.get("start", "22:00"))
    end = _parse_hhmm(quiet.get("end", "08:00"))
    if start == end:
        return False
    if start > end:
        return now_min >= start or now_min < end
    return start <= now_min < end


def _load_json(path: Path, default: dict) -> dict:
    if not path.exists():
        return default
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else default
    except (json.JSONDecodeError, OSError):
        return default


def _save_state(state: dict) -> None:
    REM_DIR.mkdir(parents=True, exist_ok=True)
    _chmod(REM_DIR, is_dir=True)
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _chmod(tmp, is_dir=False)
    os.replace(tmp, STATE_FILE)
    _chmod(STATE_FILE, is_dir=False)


def _run_script(name: str, args: list) -> str:
    res = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / name), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    return (res.stdout or res.stderr or "").strip()


def _build_message(kind: str, note: str) -> str:
    if kind == "ivy_lee_show":
        return _run_script("ivy_lee.py", ["show"])
    if kind == "ivy_lee_review":
        today_txt = _run_script("ivy_lee.py", ["show"])
        return f"Вечерний разбор дня.\n{today_txt}\n\nЗакройте выполненное и добавьте до 6 главных задач на завтра."
    if kind == "health_summary":
        return _run_script("health_log.py", ["today"])
    return note or "Напоминание."


def _send_telegram(text: str) -> bool:
    cfg = _load_json(BOT_CONFIG, {})
    token = str(cfg.get("telegram_bot_token") or "").strip()
    owner_id = int(cfg.get("owner_user_id") or 0)
    if not token or "PASTE_" in token or owner_id <= 0:
        print("Telegram не настроен в telegram-bot/config.json.")
        return False
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    data = json.dumps({"chat_id": owner_id, "text": (text or "")[:3900]}).encode("utf-8")
    req = request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with request.urlopen(req, timeout=20) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            return bool(body.get("ok"))
    except Exception:  # noqa: BLE001
        return False


def main() -> int:
    send_mode = "--send" in sys.argv
    if not SCHEDULE_FILE.exists():
        print("Нет файла reminders/schedule.json. Скопируйте schedule.template.json в schedule.json.")
        return 0

    schedule = _load_json(SCHEDULE_FILE, {})
    now = datetime.now()
    now_min = now.hour * 60 + now.minute
    day_key = logical_today().isoformat()

    if _in_quiet_hours(now_min, schedule.get("quiet_hours") or {}):
        print("Сейчас тихие часы. Напоминания отложены.")
        return 0

    state = _load_json(STATE_FILE, {"sent": {}})
    sent_map = state.setdefault("sent", {})
    due_count = 0

    for item in schedule.get("daily") or []:
        if not item.get("enabled"):
            continue
        item_id = str(item.get("id") or "").strip()
        if not item_id:
            continue
        target_min = _parse_hhmm(str(item.get("time") or "09:00"))
        if now_min < target_min:
            continue
        sent_key = f"{day_key}:{item_id}"
        if sent_map.get(sent_key):
            continue
        due_count += 1
        msg = _build_message(str(item.get("type") or ""), str(item.get("note") or ""))
        if not send_mode:
            print(f"[DRY-RUN] {item_id} ({item.get('time')}):\n{msg}\n")
            continue
        ok = _send_telegram(msg)
        if ok:
            sent_map[sent_key] = now.isoformat(timespec="seconds")
            _save_state(state)
            print(f"Отправлено: {item_id}")
        else:
            print(f"Ошибка доставки: {item_id} (повторю в следующий запуск)")

    if due_count == 0:
        print("На текущий момент новых напоминаний нет.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
