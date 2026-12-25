"""Утилиты безопасности: обезличивание текста, маскировка ключей, права 0600/0700."""

import os
from pathlib import Path
import re

SECRET_MASK_PATTERNS = [
    re.compile(r"AIza[0-9A-Za-z_\-]{15,}"),
    re.compile(r"AQ\.[0-9A-Za-z_\-]{15,}"),
    re.compile(r"\bsk-[A-Za-z0-9_\-]{15,}\b"),
    re.compile(r"\b\d{8,11}:[A-Za-z0-9_\-]{25,}\b"),
]

PHONE_RE = re.compile(r"(?:\+?\d[\d\s\-()]{8,}\d)")
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
HANDLE_RE = re.compile(r"(?<!\w)@[A-Za-z0-9_]{3,}\b")


def scrub_pii(text: str) -> str:
    """Скрывает телефоны, email, ссылки и @никнеймы перед отправкой во внешнюю модель."""
    cleaned = URL_RE.sub("[ссылка скрыта]", text)
    cleaned = EMAIL_RE.sub("[email скрыт]", cleaned)
    cleaned = HANDLE_RE.sub("[@ник скрыт]", cleaned)
    cleaned = PHONE_RE.sub("[телефон скрыт]", cleaned)
    return cleaned


def mask_secrets(text: str) -> str:
    """Удаляет возможные токены и API-ключи из сообщений об ошибках и логов."""
    masked = str(text)
    for pat in SECRET_MASK_PATTERNS:
        masked = pat.sub("[СЕКРЕТ СКРЫТ]", masked)
    return masked


def chmod_safe(path: Path, is_dir: bool = False) -> None:
    try:
        os.chmod(path, 0o700 if is_dir else 0o600)
    except OSError:
        pass
