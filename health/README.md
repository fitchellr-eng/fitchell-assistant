# Журнал здоровья (`health/`)

Все рабочие файлы с данными (`health/diary.md`, `health/metrics.md`, папка `health/analyses/`) добавлены в `.gitignore` и не попадают в git.

## Правила приватности
- Медицинские данные, анализы и фото документов не отправлять сторонним сервисам.
- Права доступа на папку: `chmod 700 health`.
- Права доступа на файлы дневника: `chmod 600 health/diary.md health/metrics.md`.
- Помощник не ставит диагнозы и не назначает лекарства: при тревожных симптомах отправляет к врачу.

## Как пользоваться (0 токенов)
```bash
# Узнать логическую дату (новый день начинается в 06:00)
python3 scripts/logical_date.py

# Показать записи за сегодня
python3 scripts/health_log.py today

# Записать показатели (всё хранится только локально)
python3 scripts/health_log.py weight 72.4
python3 scripts/health_log.py water 500
python3 scripts/health_log.py sleep 7.5
python3 scripts/health_log.py food "Завтрак: омлет и овощи"
python3 scripts/health_log.py workout "Прогулка 40 минут"
```

Дневники только пополняются: прошлые дни не перезаписываются без вашей прямой просьбы.
