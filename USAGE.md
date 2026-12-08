# Руководство пользователя

## Требования

- Python 3.11 или новее. Основная работа на стандартной библиотеке.
- Для GUI нужен tkinter (входит в стандартную сборку Python на Windows
  и macOS; на Linux ставится пакетом `python3-tk`).
- Для сглаженных форм в GUI можно поставить Pillow. Без него интерфейс
  работает на стандартных средствах tkinter.

## Быстрый старт

```bash
python -m accessminer demo
```

Команда создаёт `data/`, базу `demo.db` и отчёт в `reports/`
(`отчет.html`, `отчет.pdf`, `campaign.csv`).

То же через make:

```bash
make demo
make test
```

На Windows Makefile использует `python`, на Unix — `python3`.

## Команды

```text
python -m accessminer demo      # сгенерировать демо-данные и всё посчитать
python -m accessminer analyze   # проанализировать готовые файлы из --data-dir
python -m accessminer generate  # только сгенерировать датасет
python -m accessminer gui       # графический интерфейс
python -m accessminer           # справка
```

Полезные опции `demo`/`analyze`:

```text
--data-dir DIR                каталог с данными (по умолчанию data)
--db FILE                     файл SQLite (по умолчанию demo.db)
--out-dir DIR                 каталог отчётов (по умолчанию reports)
--json                        напечатать компактную сводку в JSON
--cost-per-entitlement RUB    годовая стоимость одной выдачи для оценки экономии
--min-support N               минимальная поддержка набора прав (по умолчанию 15)
--min-role-size N             минимальный размер роли (по умолчанию 2)
--min-users N                минимум пользователей у роли (по умолчанию 10)
```

Опции `demo`: `--seed`, `--users`.

Опции `analyze`: `--mapping FILE`, `--input-format {auto,csv,json}`.

## Формат входных данных

Каталог `--data-dir` содержит файлы таблиц. Имена файлов и колонок по умолчанию
совпадают с `model.py`:

```text
systems.csv  users.csv  accounts.csv  entitlements.csv  assignments.csv
usage_events.csv  roles.csv  role_assignments.csv  exceptions.csv
sod_rules.csv  reviews.csv
```

Колонки каждой таблицы перечислены в `accessminer/model.py` (`TABLES`).
Обязательно только то, что требует схема; пустые значения становятся NULL.

Пример строки `users.csv`:

```csv
id,name,department,title,branch,manager_id,status,hire_date
1,Иванов И.,Финансы,Экономист,Москва,,active,2020-03-01
```

## JSON-вход

Вместо `users.csv` можно положить `users.json` — список объектов или
`{"rows": [...]}`:

```json
[
  {"id": 1, "name": "Иванов И.", "department": "Финансы", "title": "Экономист",
   "branch": "Москва", "manager_id": null, "status": "active", "hire_date": "2020-03-01"}
]
```

```bash
python -m accessminer analyze --data-dir выгрузка --input-format json
```

`auto` (по умолчанию) предпочитает CSV, если файл есть, иначе берёт JSON.

## Маппинг колонок

Если во входных данных другие имена колонок, достаточно JSON-файла
соответствия `{таблица: {наша колонка: колонка в файле}}`:

```json
{
  "users": {
    "id": "user_id",
    "name": "full_name",
    "department": "dept",
    "title": "position",
    "branch": "office",
    "manager_id": "manager",
    "status": "state",
    "hire_date": "hired_at"
  },
  "accounts": {
    "id": "account_id",
    "system_id": "app_id",
    "user_id": "user_id",
    "login": "login",
    "status": "state"
  }
}
```

```bash
python -m accessminer analyze --data-dir выгрузка --mapping mapping.json
```

Колонку `id` каждой таблицы нужно сохранить хотя бы под каким-то именем:
по ней проверяются дубликаты.

## Что получается на выходе

- `reports/отчет.html` — автономный HTML без внешних ресурсов и JavaScript.
- `reports/отчет.pdf` — PDF с оглавлением, номерами страниц и графиками.
- `reports/campaign.csv` — кампания подтверждения для владельцев
  (разделитель `;`, UTF-8 BOM, чтобы открывалось в Excel).

Разделы отчёта: неиспользуемые права, отклонения от группы, разделение
обязанностей, модель ролей, кампания подтверждения, приложение с техническими
метриками, кандидатами в SoD-правила и качеством данных.

## Ошибки и ограничения

- Битый CSV, дубликаты ключей, пропавшие колонки и нарушения внешних ключей
  дают понятное сообщение и код возврата 1; старая база при этом не теряется.
- Программа ничего не отзывает: это рекомендации для ручного процесса.
- Связи «роль → права» в модели нет, поэтому легаси-роли оцениваются по
  фактическим назначениям.
- Оценка экономии появляется только при заданной стоимости выдачи.
