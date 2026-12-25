#!/usr/bin/env python3
"""Проверка репозитория на утечки секретов, личных данных и слабые права доступа.

Запуск перед любым git push:
  python3 scripts/check_leaks.py
Исправить права на личные папки и файлы (macOS / Linux):
  python3 scripts/check_leaks.py --fix-perms
"""

import os
from pathlib import Path
import re
import stat
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent

SECRET_PATTERNS = [
    ("Google API key (AIza)", re.compile(r"AIza[0-9A-Za-z_\-]{25,}")),
    ("Gemini API key (AQ.)", re.compile(r"AQ\.[0-9A-Za-z_\-]{20,}")),
    ("OpenAI / Anthropic key (sk-)", re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}\b")),
    ("Telegram bot token", re.compile(r"\b\d{8,11}:[A-Za-z0-9_\-]{30,}\b")),
    ("Private key block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{25,}\b")),
    ("Hardcoded IPv4 address", re.compile(r"\b(?!127\.0\.0\.1\b)(?!0\.0\.0\.0\b)(?:\d{1,3}\.){3}\d{1,3}\b")),
    ("Phone number (+7...)", re.compile(r"\+7[\s\-]?\(?\d{3}\)?[\s\-]?\d{3}[\s\-]?\d{2}[\s\-]?\d{2}")),
    ("Email address", re.compile(r"\b[A-Za-z0-9._%+\-]+@(?!example\.com\b)[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")),
]

PRIVATE_DIRS = ["memory", "health", "reminders", "dialog", "inbox", "outbox"]
PRIVATE_FILES = [
    "memory/MEMORY.md",
    "health/diary.md",
    "health/metrics.md",
    "reminders/ivy_lee.json",
    "reminders/schedule.json",
    "telegram-bot/config.json",
    "telegram-bot/session.json",
    "telegram-bot/usage.jsonl",
]

SKIP_PARTS = {".git", "__pycache__"}
TEXT_EXTS = {".md", ".py", ".txt", ".json", ".yaml", ".yml", ".sh", ".example"}


def _iter_files() -> list:
    if (ROOT / ".git").exists():
        res = subprocess.run(
            ["git", "ls-files"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode == 0 and res.stdout.strip():
            return [ROOT / line for line in res.stdout.splitlines() if line.strip()]
    files = []
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        if any(part in SKIP_PARTS for part in path.parts):
            continue
        files.append(path)
    return sorted(files)


def _fix_perms() -> int:
    changed = 0
    for rel in PRIVATE_DIRS:
        p = ROOT / rel
        if p.is_dir():
            mode = stat.S_IMODE(p.stat().st_mode)
            if mode != 0o700:
                os.chmod(p, 0o700)
                print(f"chmod 700 {rel}")
                changed += 1
    for rel in PRIVATE_FILES:
        p = ROOT / rel
        if p.is_file():
            mode = stat.S_IMODE(p.stat().st_mode)
            if mode != 0o600:
                os.chmod(p, 0o600)
                print(f"chmod 600 {rel}")
                changed += 1
    print(f"Исправлено прав: {changed}")
    return 0


def main() -> int:
    if "--fix-perms" in sys.argv:
        return _fix_perms()

    issues = []
    files = _iter_files()
    for path in files:
        rel = path.relative_to(ROOT).as_posix()
        name = path.name.lower()
        if rel in PRIVATE_FILES and (ROOT / ".git").exists():
            issues.append(f"ЛИЧНЫЙ ФАЙЛ В GIT: {rel}")
        if name.endswith((".db", ".sqlite", ".sqlite3", ".log", ".env", ".enc")) or name == "config.json":
            if (ROOT / ".git").exists():
                issues.append(f"ЗАПРЕЩЁННЫЙ ФАЙЛ В GIT: {rel}")
            continue
        if path.suffix.lower() not in TEXT_EXTS and path.name != ".gitignore":
            continue
        try:
            content = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for lineno, line in enumerate(content.splitlines(), start=1):
            for label, pat in SECRET_PATTERNS:
                if pat.search(line):
                    if label == "Hardcoded IPv4 address" and "0.0.0.0" in line:
                        continue
                    issues.append(f"{label} -> {rel}:{lineno}")

    if issues:
        print("НАЙДЕНЫ ПОТЕНЦИАЛЬНЫЕ УТЕЧКИ:")
        for item in issues:
            print(f"  - {item}")
        return 1

    print(f"OK: проверено файлов: {len(files)}. Секретов и личных данных не найдено.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
