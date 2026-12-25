# Безопасное обновление без потери ваших настроек (`UPDATE.md`)

При обновлении из репозитория ваши личные файлы **не должны затираться**, чтобы не проходить интервью и обучение заново.

## Что НЕ трогаем при обновлении
- `AGENTS.md`, `CLAUDE.md`, `GEMINI.md` (ваш заполненный устав)
- `memory/MEMORY.md` (ваша память)
- `skills/` (ваши собственные навыки)
- `health/` (ваш журнал здоровья)
- `reminders/` (ваши задачи Айви Ли и расписание)
- `dialog/` (ваши переписки)
- `telegram-bot/config.json`, `session.json`, `usage.jsonl`

Большинство этих файлов уже в `.gitignore`, но устав (`AGENTS.md`, `CLAUDE.md`, `GEMINI.md`) отслеживается git, поэтому обновляем **только код**.

## Готовый промпт для вашего ИИ

Отправьте своему ИИ-ассистенту (в той папке, где установлен помощник):

```text
Обнови мой проект из origin/main, НЕ затирая мои личные настройки и данные.
Строго запрещено менять: AGENTS.md, CLAUDE.md, GEMINI.md, memory/, skills/, health/, reminders/, dialog/, telegram-bot/config.json, session.json и usage.jsonl.

Сделай по шагам:
1. Выполни git fetch origin.
2. Обнови только программные файлы:
   git checkout origin/main -- telegram-bot/bot.py telegram-bot/llm_client.py telegram-bot/security.py telegram-bot/README.md telegram-bot/config.example.json scripts/
3. Сравни telegram-bot/config.example.json с моим telegram-bot/config.json и добавь только недостающие новые поля (не меняя мои ключи и token).
4. Проверь синтаксис всех .py файлов, запусти python3 scripts/check_leaks.py.
5. Если запущен Telegram-бот, перезапусти его в одном экземпляре и покажи результат команды /status.
```
