#!/usr/bin/env python3
"""Лёгкий и безопасный каркас личного Telegram-бота (только stdlib Python).

- Отвечает только владельцу (owner_user_id).
- Команды /ivy, /health, /usage, /reset работают локально за 0 токенов.
- Остальные сообщения отправляются в выбранный ИИ (gemini / openai / anthropic / none)
  с опциональным обезличиванием (scrub_pii_before_ai).
"""

import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib import error, request

BOT_DIR = Path(__file__).resolve().parent
ROOT = BOT_DIR.parent
CONFIG_FILE = BOT_DIR / "config.json"
SESSION_FILE = BOT_DIR / "session.json"
USAGE_FILE = BOT_DIR / "usage.jsonl"

sys.path.insert(0, str(BOT_DIR))
from llm_client import LLMError, generate_reply  # noqa: E402
from security import chmod_safe, mask_secrets, scrub_pii  # noqa: E402


def load_config() -> dict:
    if not CONFIG_FILE.exists():
        raise SystemExit(
            "Нет файла telegram-bot/config.json. Скопируйте config.example.json в config.json, "
            "выставьте права chmod 600 и заполните свои данные."
        )
    chmod_safe(CONFIG_FILE, is_dir=False)
    cfg = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    token = str(cfg.get("telegram_bot_token") or "").strip()
    owner_id = int(cfg.get("owner_user_id") or 0)
    if not token or "PASTE_" in token:
        raise SystemExit("Укажите свой telegram_bot_token в telegram-bot/config.json.")
    if owner_id <= 0:
        raise SystemExit("Укажите свой числовой owner_user_id в telegram-bot/config.json.")
    return cfg


def load_system_prompt() -> str:
    parts = []
    agents = ROOT / "AGENTS.md"
    mem = ROOT / "memory" / "MEMORY.md"
    if agents.exists():
        parts.append(agents.read_text(encoding="utf-8")[:6000])
    if mem.exists():
        parts.append("\n## Актуальная память владельца\n" + mem.read_text(encoding="utf-8")[:3000])
    if not parts:
        return "Ты личный помощник. Отвечай коротко, точно и безопасно."
    return "\n".join(parts)


def load_history() -> list:
    if not SESSION_FILE.exists():
        return []
    try:
        data = json.loads(SESSION_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (json.JSONDecodeError, OSError):
        return []


def save_history(history: list, max_items: int) -> None:
    trimmed = history[-max(2, max_items):]
    SESSION_FILE.write_text(json.dumps(trimmed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    chmod_safe(SESSION_FILE, is_dir=False)


def log_usage(provider: str, model: str, in_tok: int, out_tok: int) -> None:
    rec = {
        "ts": datetime.now().isoformat(timespec="seconds"),
        "provider": provider,
        "model": model,
        "in_tokens": in_tok,
        "out_tokens": out_tok,
    }
    with USAGE_FILE.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    chmod_safe(USAGE_FILE, is_dir=False)


def usage_summary() -> str:
    if not USAGE_FILE.exists():
        return "Расхода токенов пока нет."
    calls = 0
    in_sum = 0
    out_sum = 0
    for line in USAGE_FILE.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        calls += 1
        in_sum += int(rec.get("in_tokens") or 0)
        out_sum += int(rec.get("out_tokens") or 0)
    return f"Вызовов ИИ: {calls}\nВходных токенов: {in_sum}\nВыходных (включая размышления): {out_sum}"


def run_local_script(script_name: str, args: list) -> str:
    script = ROOT / "scripts" / script_name
    res = subprocess.run(
        [sys.executable, str(script), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    out = (res.stdout or res.stderr or "Готово.").strip()
    return out[:3500]


def tg_api(token: str, method: str, payload: dict, timeout: int = 35) -> dict:
    url = f"https://api.telegram.org/bot{token}/{method}"
    data = json.dumps(payload).encode("utf-8")
    req = request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="ignore")[:200]
        raise RuntimeError(mask_secrets(f"Telegram HTTP {exc.code}: {body}")) from exc


def send_message(token: str, chat_id: int, text: str) -> None:
    chunk = (text or "Пустой ответ.")[:3900]
    tg_api(token, "sendMessage", {"chat_id": chat_id, "text": chunk})


def handle_text(cfg: dict, text: str) -> str:
    stripped = text.strip()
    low = stripped.lower()

    if low in ("/start", "/help"):
        return (
            "Личный помощник готов к работе.\n"
            "Команды за 0 токенов:\n"
            "/ivy - задачи на сегодня (метод Айви Ли)\n"
            "/ivy add Текст - добавить задачу\n"
            "/ivy done 1 - отметить выполненной\n"
            "/health today - записи здоровья за сегодня\n"
            "/health weight 72.5 - записать вес/воду/сон/питание\n"
            "/usage - статистика токенов\n"
            "/reset - сбросить историю диалога\n"
            "Обычный текст уходит в настроенную ИИ-модель."
        )

    if low == "/reset":
        save_history([], int(cfg.get("max_history_messages", 10)))
        return "История диалога очищена."

    if low == "/usage":
        return usage_summary()

    if low == "/ivy" or low.startswith("/ivy "):
        parts = stripped.split()[1:]
        if not parts:
            return run_local_script("ivy_lee.py", ["show"])
        if parts[0].lower() == "add" and len(parts) > 1:
            return run_local_script("ivy_lee.py", ["add", " ".join(parts[1:])])
        return run_local_script("ivy_lee.py", parts)

    if low == "/health" or low.startswith("/health "):
        parts = stripped.split()[1:]
        if not parts:
            return run_local_script("health_log.py", ["today"])
        if parts[0].lower() in ("food", "workout", "note") and len(parts) > 1:
            return run_local_script("health_log.py", [parts[0].lower(), " ".join(parts[1:])])
        return run_local_script("health_log.py", parts)

    user_text = scrub_pii(stripped) if cfg.get("scrub_pii_before_ai", True) else stripped
    history = load_history()
    history.append({"role": "user", "content": user_text})
    max_items = int(cfg.get("max_history_messages", 10))
    provider = str(cfg.get("provider", "none"))
    model = str(cfg.get("model", ""))
    timeout = int(cfg.get("request_timeout_seconds", 30))

    try:
        reply, in_tok, out_tok = generate_reply(
            provider=provider,
            api_key=str(cfg.get("api_key", "")),
            model=model,
            system_prompt=load_system_prompt(),
            history=history[-max_items:],
            timeout=timeout,
        )
    except LLMError as exc:
        return f"Не удалось получить ответ ИИ: {mask_secrets(str(exc))}"

    history.append({"role": "assistant", "content": reply})
    save_history(history, max_items)
    if in_tok or out_tok:
        log_usage(provider, model, in_tok, out_tok)
    return reply


def main() -> int:
    cfg = load_config()
    token = str(cfg["telegram_bot_token"]).strip()
    owner_id = int(cfg["owner_user_id"])
    offset = 0
    print("Бот запущен (режим одного владельца). Остановка: Ctrl+C.")
    while True:
        try:
            data = tg_api(token, "getUpdates", {"offset": offset, "timeout": 25}, timeout=35)
            for upd in data.get("result") or []:
                offset = max(offset, int(upd.get("update_id", 0)) + 1)
                msg = upd.get("message") or {}
                from_user = msg.get("from") or {}
                user_id = int(from_user.get("id") or 0)
                if user_id != owner_id:
                    continue
                chat_id = int((msg.get("chat") or {}).get("id") or 0)
                text = str(msg.get("text") or "").strip()
                if not text or not chat_id:
                    continue
                reply = handle_text(cfg, text)
                send_message(token, chat_id, reply)
        except KeyboardInterrupt:
            print("\nБот остановлен.")
            return 0
        except Exception as exc:  # noqa: BLE001
            print(mask_secrets(f"Сбой цикла опроса: {exc}"), flush=True)
            time.sleep(5)


if __name__ == "__main__":
    raise SystemExit(main())
