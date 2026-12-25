#!/usr/bin/env python3
"""Лёгкий и безопасный каркас личного Telegram-бота (только stdlib Python).

Возможности:
- Отвечает только владельцу (owner_user_id).
- Защита от двойного запуска (lock-файл, предотвращает ошибку 409 Conflict).
- Команды за 0 токенов: /ivy, /health, /status, /usage, /reset.
- Текст и фото (vision): Gemini, OpenAI (Codex), Anthropic (Claude) или none.
- Голосовые и аудио: локальный whisper (0 токенов), OpenAI gpt-transcribe,
  Gemini inlineData (для Claude можно задать voice_provider + voice_api_key).
- Авто-сброс сессии после паузы (session_gap_hours) и журнал dialog/YYYY-MM-DD.md (0600).
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from urllib import error, request

BOT_DIR = Path(__file__).resolve().parent
ROOT = BOT_DIR.parent
CONFIG_FILE = BOT_DIR / "config.json"
SESSION_FILE = BOT_DIR / "session.json"
USAGE_FILE = BOT_DIR / "usage.jsonl"
LOCK_FILE = BOT_DIR / "bot.lock"
DIALOG_DIR = ROOT / "dialog"
MAX_VOICE_BYTES = 10 * 1024 * 1024
MAX_IMAGE_BYTES = 8 * 1024 * 1024

sys.path.insert(0, str(BOT_DIR))
sys.path.insert(0, str(ROOT / "scripts"))
from llm_client import (  # noqa: E402
    LLMError,
    generate_reply,
    transcribe_audio_gemini,
    transcribe_audio_openai,
)
from logical_date import logical_today  # noqa: E402
from security import chmod_safe, mask_secrets, scrub_pii  # noqa: E402


def acquire_lock():
    """Не даёт случайно запустить вторую копию бота (защита от 409 Conflict)."""
    fh = LOCK_FILE.open("w", encoding="utf-8")
    chmod_safe(LOCK_FILE, is_dir=False)
    try:
        import fcntl
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except ImportError:
        pass
    except OSError:
        fh.close()
        raise SystemExit("Бот уже запущен (обнаружен активный bot.lock). Вторая копия не стартует.")
    fh.write(str(os.getpid()))
    fh.flush()
    return fh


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


def load_session(gap_hours: float = 6.0) -> list:
    if not SESSION_FILE.exists():
        return []
    try:
        age_sec = time.time() - SESSION_FILE.stat().st_mtime
        if gap_hours > 0 and age_sec > gap_hours * 3600:
            return []
        data = json.loads(SESSION_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (json.JSONDecodeError, OSError):
        return []


def save_session(history: list, max_items: int) -> None:
    trimmed = history[-max(2, max_items):]
    SESSION_FILE.write_text(json.dumps(trimmed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    chmod_safe(SESSION_FILE, is_dir=False)


def append_dialog_log(role: str, text: str) -> None:
    try:
        DIALOG_DIR.mkdir(parents=True, exist_ok=True)
        chmod_safe(DIALOG_DIR, is_dir=True)
        day = logical_today().isoformat()
        path = DIALOG_DIR / f"{day}.md"
        stamp = datetime.now().strftime("%H:%M")
        safe_text = mask_secrets((text or "").strip())
        with path.open("a", encoding="utf-8") as fh:
            fh.write(f"[{stamp}] {role}: {safe_text}\n\n")
        chmod_safe(path, is_dir=False)
    except OSError:
        pass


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


def status_summary(cfg: dict) -> str:
    provider = str(cfg.get("provider", "none")).lower().strip()
    model = str(cfg.get("model") or "-")
    voice_mode = str(cfg.get("voice_mode", "auto")).lower().strip()
    voice_provider = str(cfg.get("voice_provider") or provider).lower().strip()
    has_whisper_cli = bool(shutil.which("whisper-cli") and str(cfg.get("whisper_model_path") or "").strip())
    has_whisper_py = bool(shutil.which("whisper"))
    whisper_state = "да" if (has_whisper_cli or has_whisper_py) else "нет"
    mem_state = "да" if (ROOT / "memory" / "MEMORY.md").exists() else "нет"
    hist = load_session(float(cfg.get("session_gap_hours", 6)))
    return (
        f"Провайдер ИИ: {provider}\n"
        f"Модель: {model}\n"
        f"Режим голосовых: {voice_mode} (провайдер: {voice_provider})\n"
        f"Локальный whisper: {whisper_state}\n"
        f"Обезличивание перед ИИ: {'вкл' if cfg.get('scrub_pii_before_ai', True) else 'выкл'}\n"
        f"Журнал диалогов (dialog/): {'вкл' if cfg.get('save_dialog_log', False) else 'выкл'}\n"
        f"Только личный чат (private): да\n"
        f"Личная память MEMORY.md: {mem_state}\n"
        f"Сообщений в текущей сессии: {len(hist)}"
    )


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


def download_tg_file(token: str, file_id: str, max_bytes: int = MAX_VOICE_BYTES, timeout: int = 35) -> tuple:
    """Скачивает файл из Telegram в память с проверкой размера. Возвращает (bytes, file_path)."""
    meta = tg_api(token, "getFile", {"file_id": file_id}, timeout=timeout)
    result = meta.get("result") or {}
    file_path = str(result.get("file_path") or "").strip()
    if not file_path:
        raise RuntimeError("Telegram не вернул путь к файлу.")
    file_size = int(result.get("file_size") or 0)
    if file_size > max_bytes:
        raise RuntimeError(f"Файл слишком большой (лимит {max_bytes // (1024 * 1024)} МБ).")
    url = f"https://api.telegram.org/file/bot{token}/{file_path}"
    try:
        with request.urlopen(url, timeout=timeout) as resp:
            raw = resp.read(max_bytes + 1)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(mask_secrets(f"Не удалось скачать файл: {exc}")) from exc
    if len(raw) > max_bytes:
        raise RuntimeError(f"Файл превышает лимит {max_bytes // (1024 * 1024)} МБ.")
    return (raw, file_path)


def _transcribe_local_whisper(cfg: dict, audio_path: Path) -> str:
    """Пробует расшифровать локально через whisper-cli или whisper (0 токенов)."""
    whisper_cli = shutil.which("whisper-cli")
    model_path = str(cfg.get("whisper_model_path") or "").strip()
    if whisper_cli and model_path and Path(model_path).is_file():
        res = subprocess.run(
            [whisper_cli, "-m", model_path, "-l", "auto", "-nt", "-f", str(audio_path)],
            capture_output=True,
            text=True,
            timeout=90,
            check=False,
        )
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()

    whisper_py = shutil.which("whisper")
    if whisper_py:
        with tempfile.TemporaryDirectory() as out_dir:
            chmod_safe(Path(out_dir), is_dir=True)
            res = subprocess.run(
                [whisper_py, str(audio_path), "--output_format", "txt", "--output_dir", out_dir, "--fp16", "False"],
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
            txt_file = Path(out_dir) / f"{audio_path.stem}.txt"
            if res.returncode == 0 and txt_file.is_file():
                return txt_file.read_text(encoding="utf-8", errors="ignore").strip()
    return ""


def _resolve_voice_credentials(cfg: dict) -> tuple:
    """Определяет (provider, api_key, model) для облачной расшифровки голосовых."""
    main_provider = str(cfg.get("provider", "none")).lower().strip()
    v_provider = str(cfg.get("voice_provider") or "").lower().strip()
    v_key = str(cfg.get("voice_api_key") or "").strip()
    v_model = str(cfg.get("voice_model") or "").strip()

    if v_provider:
        key = v_key or (str(cfg.get("api_key") or "").strip() if v_provider == main_provider else "")
        model = v_model or ("gpt-transcribe" if v_provider == "openai" else str(cfg.get("model") or ""))
        return (v_provider, key, model)

    if main_provider == "openai":
        return ("openai", str(cfg.get("api_key") or "").strip(), v_model or "gpt-transcribe")
    if main_provider == "gemini":
        return ("gemini", str(cfg.get("api_key") or "").strip(), str(cfg.get("model") or ""))
    return (main_provider, "", "")


def transcribe_voice_message(cfg: dict, token: str, media: dict, is_audio: bool = False) -> tuple:
    """Возвращает (text, source_label). Поддерживает local whisper, OpenAI и Gemini."""
    max_sec = max(10, int(cfg.get("max_voice_seconds", 180)))
    duration = int(media.get("duration") or 0)
    if duration > max_sec:
        raise RuntimeError(f"Голосовое длиннее лимита ({max_sec} сек). Отправьте сообщение короче.")
    file_size = int(media.get("file_size") or 0)
    if file_size > MAX_VOICE_BYTES:
        raise RuntimeError("Аудиофайл слишком большой (лимит 10 МБ).")
    file_id = str(media.get("file_id") or "").strip()
    if not file_id:
        raise RuntimeError("Не найден идентификатор аудиофайла.")

    timeout = max(30, int(cfg.get("request_timeout_seconds", 30)))
    audio_bytes, tg_path = download_tg_file(token, file_id, max_bytes=MAX_VOICE_BYTES, timeout=timeout)
    ext = Path(tg_path).suffix.lower() or (".mp3" if is_audio else ".ogg")
    mime_type = str(media.get("mime_type") or ("audio/mpeg" if is_audio else "audio/ogg")).strip()
    mode = str(cfg.get("voice_mode", "auto")).lower().strip()
    v_provider, v_key, v_model = _resolve_voice_credentials(cfg)

    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(prefix="tg_voice_", suffix=ext, delete=False) as tf:
            tmp_path = Path(tf.name)
            tf.write(audio_bytes)
        chmod_safe(tmp_path, is_dir=False)

        if mode in ("auto", "local"):
            local_text = _transcribe_local_whisper(cfg, tmp_path)
            if local_text:
                return (local_text, "whisper (0 токенов)")
            if mode == "local":
                raise RuntimeError(
                    "Локальный whisper не найден (или не указан whisper_model_path в config.json)."
                )

        target_provider = v_provider if mode == "auto" else mode
        if target_provider == "openai" and v_key:
            text, in_tok, out_tok = transcribe_audio_openai(
                api_key=v_key,
                model=v_model or "gpt-transcribe",
                audio_bytes=audio_bytes,
                filename=f"voice{ext}",
                mime_type=mime_type,
                timeout=max(45, timeout),
            )
            if in_tok or out_tok:
                log_usage("openai-voice", v_model or "gpt-transcribe", in_tok, out_tok)
            if text:
                return (text, f"OpenAI ({v_model or 'gpt-transcribe'})")
            raise RuntimeError("Не удалось распознать речь в аудио (OpenAI).")

        if target_provider == "gemini" and v_key:
            text, in_tok, out_tok = transcribe_audio_gemini(
                api_key=v_key,
                model=v_model,
                audio_bytes=audio_bytes,
                mime_type=mime_type,
                timeout=max(45, timeout),
            )
            if in_tok or out_tok:
                log_usage("gemini-voice", v_model, in_tok, out_tok)
            if text:
                return (text, "Gemini API")
            raise RuntimeError("Не удалось распознать речь в аудио (Gemini).")

        raise RuntimeError(
            "Распознавание голосовых не настроено для текущего провайдера. "
            "Варианты: установите локальный whisper (0 токенов), выберите openai/gemini "
            "или для Claude укажите отдельные voice_provider (openai/gemini) и voice_api_key в config.json."
        )
    finally:
        if tmp_path is not None and tmp_path.exists():
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def handle_text(cfg: dict, text: str, image_bytes: bytes = None, image_mime: str = "image/jpeg") -> str:
    stripped = (text or "").strip()
    low = stripped.lower()

    if not image_bytes:
        if low in ("/start", "/help"):
            return (
                "Личный помощник готов к работе.\n"
                "Команды за 0 токенов:\n"
                "/ivy - задачи на сегодня (метод Айви Ли)\n"
                "/ivy add Текст - добавить задачу\n"
                "/ivy done 1 - отметить выполненной\n"
                "/health today - записи здоровья за сегодня\n"
                "/health weight 72.5 - записать вес/воду/сон/питание\n"
                "/status - текущие настройки и режим голосовых\n"
                "/usage - статистика токенов\n"
                "/reset - сбросить историю диалога\n"
                "Текст, фото и голосовые обрабатываются настроенной моделью."
            )

        if low == "/reset":
            save_session([], int(cfg.get("max_history_messages", 10)))
            return "История диалога очищена."

        if low == "/usage":
            return usage_summary()

        if low == "/status":
            return status_summary(cfg)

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

    if not stripped and image_bytes:
        stripped = "Кратко опиши, что на изображении, и выдели главное."

    user_text = scrub_pii(stripped) if cfg.get("scrub_pii_before_ai", True) else stripped
    gap_hours = float(cfg.get("session_gap_hours", 6))
    history = load_session(gap_hours)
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
            image_bytes=image_bytes,
            image_mime=image_mime,
        )
    except LLMError as exc:
        return f"Не удалось получить ответ ИИ: {mask_secrets(str(exc))}"

    history.append({"role": "assistant", "content": reply})
    save_session(history, max_items)
    if in_tok or out_tok:
        log_usage(provider, model, in_tok, out_tok)
    if cfg.get("save_dialog_log", False):
        label = "[фото] " + user_text if image_bytes else user_text
        append_dialog_log("Владелец", label)
        append_dialog_log("Помощник", reply)
    return reply


def should_handle_message(msg: dict, owner_id: int) -> bool:
    """Разрешает обработку только личных сообщений от владельца (chat.type == 'private')."""
    if not isinstance(msg, dict) or owner_id <= 0:
        return False
    from_user = msg.get("from") or {}
    chat = msg.get("chat") or {}
    try:
        user_id = int(from_user.get("id") or 0)
        chat_id = int(chat.get("id") or 0)
    except (TypeError, ValueError):
        return False
    chat_type = str(chat.get("type") or "").strip().lower()
    return user_id == owner_id and chat_id == owner_id and chat_type == "private"


def _image_mime_from_path(file_path: str) -> str:
    ext = Path(file_path).suffix.lower()
    if ext == ".png":
        return "image/png"
    if ext == ".webp":
        return "image/webp"
    if ext == ".gif":
        return "image/gif"
    return "image/jpeg"


def main() -> int:
    _lock_handle = acquire_lock()  # удерживается до завершения процесса
    cfg = load_config()
    token = str(cfg["telegram_bot_token"]).strip()
    owner_id = int(cfg["owner_user_id"])
    offset = 0
    print("Бот запущен (режим одного владельца, lock активен). Остановка: Ctrl+C.")
    try:
        while True:
            try:
                data = tg_api(token, "getUpdates", {"offset": offset, "timeout": 25}, timeout=35)
                for upd in data.get("result") or []:
                    offset = max(offset, int(upd.get("update_id", 0)) + 1)
                    msg = upd.get("message") or {}
                    if not should_handle_message(msg, owner_id):
                        continue
                    chat_id = int((msg.get("chat") or {}).get("id") or 0)

                    voice = msg.get("voice")
                    audio = msg.get("audio")
                    if voice or audio:
                        try:
                            transcript, source = transcribe_voice_message(
                                cfg,
                                token,
                                voice if voice else audio,
                                is_audio=bool(audio and not voice),
                            )
                        except (LLMError, RuntimeError, subprocess.TimeoutExpired) as exc:
                            send_message(token, chat_id, f"Не удалось расшифровать голосовое: {mask_secrets(str(exc))}")
                            continue
                        reply = handle_text(cfg, transcript)
                        send_message(token, chat_id, f"Распознано ({source}): {transcript}\n\n{reply}")
                        continue

                    photos = msg.get("photo")
                    if photos:
                        best = photos[-1]
                        caption = str(msg.get("caption") or "").strip()
                        try:
                            img_bytes, img_path = download_tg_file(
                                token,
                                str(best.get("file_id") or ""),
                                max_bytes=MAX_IMAGE_BYTES,
                            )
                        except RuntimeError as exc:
                            send_message(token, chat_id, f"Не удалось загрузить фото: {mask_secrets(str(exc))}")
                            continue
                        reply = handle_text(cfg, caption, image_bytes=img_bytes, image_mime=_image_mime_from_path(img_path))
                        send_message(token, chat_id, reply)
                        continue

                    text = str(msg.get("text") or "").strip()
                    if not text:
                        continue
                    reply = handle_text(cfg, text)
                    send_message(token, chat_id, reply)
            except KeyboardInterrupt:
                print("\nБот остановлен.")
                return 0
            except Exception as exc:  # noqa: BLE001
                print(mask_secrets(f"Сбой цикла опроса: {exc}"), flush=True)
                time.sleep(5)
    finally:
        try:
            _lock_handle.close()
        except OSError:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
