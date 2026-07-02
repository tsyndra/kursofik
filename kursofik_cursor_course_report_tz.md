# ТЗ для Cursor: ежедневный отчет по неправильному порядку пробития блюд официантами

## Цель

Нужно довести проект до рабочей версии, которая каждый день формирует отчет:

> В каких заказах официант пробил блюда не в правильном порядке по курсам.

Пример нарушения:

```text
Официант сначала пробил роллы / горячее, а потом салат / суп / закуску.
```

Отчет должен показывать:

- дату отчета;
- ресторан / подразделение;
- официанта;
- номер заказа;
- время событий;
- какие блюда были пробиты;
- какой курс ожидался;
- где именно нарушен порядок;
- ссылку/идентификаторы для проверки в iiko, если доступны.

---

## Как запустить сейчас (as-is)

Проект уже умеет ходить в **iikoServer (on‑prem REST)** и отправлять Telegram‑отчёт.

Команды:

```bash
python -m src.main course-report
python -m src.main order-ops
```

Переменные окружения (в `.env`):

- `IIKO_BASE_URL`, `IIKO_LOGIN`, `IIKO_PASSWORD` или `IIKO_PASSWORD_SHA1`
- `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`

Источник событий: `GET /api/events` на iikoServer (XML `eventsList`, тип `addItemToOrder`).

---

## Важное правило логики

Нельзя определять нарушение просто по названию блюда через `contains`.

Правильная логика:

1. Получить события добавления блюд в заказ из журнала iiko.
2. Для каждого блюда определить его курс:
   - через справочник номенклатуры iiko;
   - через заранее собранный `dish_course_index.json`;
   - только в крайнем случае через fallback-правила.
3. Восстановить порядок добавления блюд в заказ.
4. Проверить, что курсы идут в разрешенном порядке.
5. Если более поздний курс был пробит раньше более раннего — это нарушение.

---

## Текущее состояние проекта

В репозитории уже есть рабочий каркас on‑prem отчётов:

```text
scripts/send_course_report_telegram.py
scripts/send_order_operations_telegram.py
src/main.py
src/iiko_resto.py
src/events_parser.py
src/course_rules.py
src/dish_index.py
config/courses.yaml
```

Но проект всё ещё не “закрыт” по требованиям (есть критичные гэпы).

Критичные проблемы:

1. В `config/courses.yaml` включена `nomenclature.enabled: true`, а значит для нормальной работы нужен индекс блюд:

```text
data/dish_course_index.json
```

Если индекса нет, отчёт либо падает (это правильно), либо рискует уйти в “пустой” режим.

2. Сейчас в CLI нет команды, которая гарантированно собирает `data/dish_course_index.json` из выгрузки справочника блюд (нужен явный инструмент сборки индекса).

3. Файлы `src/iiko_cloud.py` и `src/iiko_client.py` пытаются загрузить `.pyc`:

```text
iiko_cloud.cpython-310.pyc
iiko_client.cpython-310.pyc
```

Эти `.pyc` отсутствуют. Так делать нельзя. Нужно восстановить нормальный Python-код.

4. Группировка заказов сейчас делается только по `orderNum` (риск склейки заказов из разных подразделений/терминалов).

---

# Часть 1. Исправить структуру проекта

## 1.1. Убрать загрузку `.pyc`

Найти файлы:

```text
src/iiko_cloud.py
src/iiko_client.py
```

Удалить из них логику загрузки байткода `.pyc`.

Нужно, чтобы это были обычные Python-модули с исходным кодом.

---

# Часть 2. Добавить CLI-команды

Открыть:

```text
src/main.py
```

Добавить команды:

```bash
build-dish-index
```

Итоговый CLI должен поддерживать:

```bash
python -m src.main course-report
python -m src.main order-ops
python -m src.main build-dish-index
```

---

## 2.1. Команда `build-dish-index`

Назначение: собрать индекс `блюдо → rank курса` для сопоставления строк из журнала `addItemToOrder`.

Файл результата:

```text
data/dish_course_index.json
```

Команда:

```bash
python -m src.main build-dish-index
```

Логика:

1. Прочитать `config/courses.yaml` (источник правил ранжирования папок/групп по `rank`).
2. Прочитать выгрузку справочника блюд (продукты + группы) в JSON из `data/` (см. ниже формат входного файла).
3. Для каждого блюда (type `DISH`/`PREPARED`) найти цепочку групп (`category`/`parent`) и определить `rank` по:
   - `nomenclature.ranks_by_group_id` (UUID → rank), если задано;
   - иначе по названию папки через `nomenclature.ranks_by_folder_name` (name → rank).
4. Сохранить индекс `normalized_dish_name → rank` в `data/dish_course_index.json`.

Формат **входной** выгрузки (минимально необходимое; ключи должны соответствовать ожиданиям `src/dish_index.py` / `src/iiko_nomenclature.py`):

```json
{
  "products": [
    {
      "id": "uuid-or-int",
      "name": "Суп мисо",
      "type": "DISH",
      "deleted": false,
      "category": "group-uuid",
      "parent": "group-uuid"
    }
  ],
  "groups": [
    {
      "id": "group-uuid",
      "name": "Супы",
      "type": "GROUP",
      "parent": "parent-group-uuid"
    }
  ]
}
```

Формат **выходного** индекса (`data/dish_course_index.json`):

```json
{
  "version": 1,
  "built_at": "2026-05-08T12:00:00+00:00",
  "by_normalized_name": {
    "суп мисо": 0,
    "филадельфия": 1
  },
  "stats": {
    "dishes_in_index": 1100,
    "unmapped_folder_count": 134,
    "folder_nodes_total": 560
  },
  "unmapped_folder_names": ["Напитки", "Соусы"]
}
```

---

# Часть 3. Исправить `config/courses.yaml`

`config/courses.yaml` в проекте — это конфиг рангов (rank), а не список “courses” по названиям.

Нужно привести конфиг к структуре, которую реально читает `CourseResolver.from_yaml()`:

```yaml
rank_labels:
  0: VIP
  1: Курс_1
  2: Курс_2
  3: Курс_3
  4: Курс_4

nomenclature:
  enabled: true
  legacy_fallback: false
  dish_index_path: "data/dish_course_index.json"
  ranks_by_group_id: {}
  ranks_by_folder_name:
    Супы: 0
    Салаты: 0
    Роллы: 1
    Горячие блюда: 2
    Закуски: 3
    Десерты: 4

rules: []

ignore_unmapped: true
```

Важно:

- одинаковый `rank` подряд **не нарушение**;
- нарушение — если в цепочке блюд встретился шаг с меньшим `rank`, чем максимум ранее увиденного;
- напитки/соусы/модификаторы лучше не маппить (т.е. оставить без `rank` и игнорировать в цепочке).

---

# Часть 4. Исправить группировку заказов

## Проблема

Сейчас нельзя группировать события только по номеру заказа.

Плохо:

```python
dict[int, list[DishEvent]]
```

Почему плохо:

- `orderNum` может повторяться;
- в разных ресторанах номера заказов могут совпадать;
- в разные смены номера могут совпадать;
- можно случайно склеить два разных заказа.

---

## Нужно сделать

Создать ключ заказа:

```python
@dataclass(frozen=True)
class OrderKey:
    order_id: str | None
    department_id: str | None
    terminal: str | None
    order_num: int | str | None
```

Логика:

```python
def make_order_key(event: DishEvent) -> OrderKey:
    if event.order_id:
        return OrderKey(
            order_id=event.order_id,
            department_id=None,
            terminal=None,
            order_num=None,
        )

    return OrderKey(
        order_id=None,
        department_id=event.department_id,
        terminal=event.terminal,
        order_num=event.order_num,
    )
```

Везде заменить группировку по `orderNum` на группировку по `OrderKey`.

---

# Часть 5. Исправить модель события блюда

Модель `DishEvent` должна соответствовать фактическому XML iikoServer `/api/events` и быть достаточной для:

- группировки по заказу (`order_id` либо `(department_id, terminal, order_num)`);
- восстановления порядка (`journal_seq`);
- отображения в Telegram (`at`, `dish_raw`, `waiter`/`user`, `terminal`, `department_id`).

Она должна содержать минимум:

```python
@dataclass
class DishEvent:
    event_id: str
    event_type: str
    journal_seq: int
    at: datetime

    order_num: int
    order_id: str | None

    dish_raw: str
    dish_normalized: str

    waiter: str | None
    user: str | None

    terminal: str | None
    department_id: str | None
```

Важно:

- `journal_seq` — порядковый номер события в XML/журнале;
- именно он должен быть главным порядком событий;
- `at` использовать для отображения, но не как единственный источник порядка.

---

# Часть 6. Исправить сортировку событий

## Правило

Порядок блюд внутри заказа определять так:

```python
events.sort(key=lambda e: e.journal_seq)
```

Не так:

```python
events.sort(key=lambda e: e.at)
```

Почему:

- время события в iiko может быть одинаковым;
- время может расходиться;
- порядок в XML/журнале надежнее для восстановления последовательности.

---

# Часть 7. Исправить проверку нарушения

Создать или исправить функцию:

```python
def find_course_violations(events: list[DishEvent]) -> list[CourseViolation]:
    violations = []

    known_events = [
        event for event in events
        if event.course_order is not None
    ]

    known_events.sort(key=lambda e: e.journal_seq)

    max_seen_course_order = None
    max_seen_event = None

    for event in known_events:
        if max_seen_course_order is None:
            max_seen_course_order = event.course_order
            max_seen_event = event
            continue

        if event.course_order < max_seen_course_order:
            violations.append(
                CourseViolation(
                    previous=max_seen_event,
                    current=event,
                    reason="Блюдо более раннего курса пробито после блюда более позднего курса",
                )
            )
        else:
            max_seen_course_order = event.course_order
            max_seen_event = event

    return violations
```

Пример:

```text
10:00 Ролл Филадельфия -> rolls / 30
10:03 Суп мисо -> soups / 20
```

Это нарушение, потому что `20 < 30`.

---

# Часть 8. Добавить отчет по несмапленным блюдам

Очень важно.

Если блюдо не удалось привязать к курсу, отчет может молча пропустить нарушение.

Нужно после каждого запуска сохранять файл:

```text
reports/unmapped_dishes_YYYY-MM-DD.json
```

Формат:

```json
{
  "date": "2026-05-08",
  "items": [
    {
      "dishName": "Название блюда",
      "count": 12,
      "examples": [
        {
          "orderNum": "123",
          "departmentName": "Хатимаки ...",
          "waiterName": "Иван"
        }
      ]
    }
  ]
}
```

И в Telegram-отчет добавить блок:

```text
Не распознано блюд: 17
Топ несопоставленных:
1. Название — 12 раз
2. Название — 8 раз
3. Название — 5 раз
```

---

# Часть 9. Формат Telegram-отчета

## Если нарушений нет

```text
✅ Нарушений порядка пробития блюд не найдено

Дата: 08.05.2026
Проверено заказов: 312
Проверено позиций: 1840
Не распознано блюд: 7
```

---

## Если нарушения есть

```text
⚠️ Нарушения порядка пробития блюд
Дата: 08.05.2026

Итого:
Заказов с нарушениями: 6
Всего нарушений: 9
Не распознано блюд: 14

1) Хатимаки Московский
Официант: Иван Петров
Заказ: 128
Время: 14:22

Порядок:
14:18 — Филадельфия — Роллы
14:22 — Суп мисо — Супы ❌

Проблема:
Суп пробит после роллов.

2) Хатимаки Центральный
Официант: Анна Иванова
Заказ: 95
Время: 19:40

Порядок:
19:33 — Горячий wok — Горячее
19:40 — Салат чука — Закуски ❌

Проблема:
Закуска пробита после горячего.
```

---

# Часть 10. Добавить ежедневный запуск

## Вариант через cron

Создать скрипт:

```text
scripts/run_daily_course_report.sh
```

Содержимое:

```bash
#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="/opt/kursofik"   # <-- путь к репозиторию на сервере
VENV_DIR="$PROJECT_DIR/.venv" # <-- путь к venv (если используете)

cd "$PROJECT_DIR"

if [ -d "$VENV_DIR" ]; then
  # shellcheck disable=SC1090
  source "$VENV_DIR/bin/activate"
fi

export COURSE_REPORT_DAY="yesterday"

PYTHONPATH=. python -m src.main course-report
```

Сделать исполняемым:

```bash
chmod +x scripts/run_daily_course_report.sh
```

Cron:

```bash
crontab -e
```

Добавить:

```cron
30 8 * * * /opt/kursofik/scripts/run_daily_course_report.sh >> /opt/kursofik/logs/course_report_cron.log 2>&1
```

---

# Часть 11. Добавить проверки перед запуском отчета

Перед запуском `course-report` нужно проверить:

1. Есть ли `.env`.
2. Есть ли `TELEGRAM_BOT_TOKEN`.
3. Есть ли `TELEGRAM_CHAT_ID`.
4. Есть ли `data/dish_course_index.json`.
5. Можно ли прочитать XML/журнал событий.
6. Есть ли события `addItemToOrder` за дату.
7. Есть ли хотя бы одно распознанное блюдо.

Если чего-то нет — отчет не должен молча писать “нарушений нет”.

Он должен писать понятную ошибку:

```text
❌ Отчет не сформирован

Причина:
Не найден data/dish_course_index.json

Что сделать:
python -m src.main build-dish-index --products-dump data/products_dump.json
COURSE_REPORT_DAY=yesterday PYTHONPATH=. python -m src.main course-report
```

---

# Часть 12. Добавить dry-run режим

Команда:

```bash
python -m src.main course-report --date yesterday --dry-run
```

Должна:

- не отправлять Telegram;
- вывести отчет в консоль;
- сохранить JSON-результат в `reports/`.

Файлы:

```text
reports/course_report_YYYY-MM-DD.json
reports/course_report_YYYY-MM-DD.txt
reports/unmapped_dishes_YYYY-MM-DD.json
```

---

# Часть 13. JSON-результат отчета

Сохранять:

```text
reports/course_report_YYYY-MM-DD.json
```

Формат:

```json
{
  "date": "2026-05-08",
  "summary": {
    "orders_checked": 312,
    "positions_checked": 1840,
    "orders_with_violations": 6,
    "violations_total": 9,
    "unmapped_dishes_total": 14
  },
  "violations": [
    {
      "departmentName": "Хатимаки Московский",
      "waiterName": "Иван Петров",
      "orderNum": "128",
      "orderId": "order-id",
      "violationAt": "2026-05-08T14:22:00",
      "previous": {
        "dishName": "Филадельфия",
        "course": "Роллы",
        "courseOrder": 30,
        "at": "2026-05-08T14:18:00"
      },
      "current": {
        "dishName": "Суп мисо",
        "course": "Супы",
        "courseOrder": 20,
        "at": "2026-05-08T14:22:00"
      }
    }
  ]
}
```

---

# Часть 14. Тесты

Добавить тесты:

```text
tests/test_course_rules.py
tests/test_course_resolver.py
tests/test_order_grouping.py
```

---

## 14.1. Тест: правильный порядок

```python
def test_no_violation_when_courses_go_forward():
    events = [
        make_event("Салат", 10, 1),
        make_event("Суп", 20, 2),
        make_event("Ролл", 30, 3),
    ]

    violations = find_course_violations(events)

    assert violations == []
```

---

## 14.2. Тест: нарушение

```python
def test_violation_when_early_course_after_late_course():
    events = [
        make_event("Ролл", 30, 1),
        make_event("Суп", 20, 2),
    ]

    violations = find_course_violations(events)

    assert len(violations) == 1
```

---

## 14.3. Тест: одинаковый курс не нарушение

```python
def test_same_course_is_not_violation():
    events = [
        make_event("Филадельфия", 30, 1),
        make_event("Калифорния", 30, 2),
    ]

    violations = find_course_violations(events)

    assert violations == []
```

---

## 14.4. Тест: разные рестораны с одинаковым номером заказа не склеиваются

```python
def test_same_order_num_different_departments_not_merged():
    event_1 = make_event(
        dish_name="Ролл",
        course_order=30,
        journal_seq=1,
        order_num=100,
        department_id="rest-1",
    )

    event_2 = make_event(
        dish_name="Суп",
        course_order=20,
        journal_seq=2,
        order_num=100,
        department_id="rest-2",
    )

    grouped = group_events_by_order([event_1, event_2])

    assert len(grouped) == 2
```

---

# Часть 15. Команды проверки

После исправлений выполнить:

```bash
python -m compileall src
```

```bash
pytest -q
```

Собрать справочники:

```bash
python -m src.main dump-iiko-nomenclature
python -m src.main cache-products
python -m src.main build-dish-index
```

Проверить отчет без отправки:

```bash
python -m src.main course-report --date yesterday --dry-run
```

Проверить отправку:

```bash
python -m src.main course-report --date yesterday --send-telegram
```

---

# Часть 16. Критерии готовности

Работа считается выполненной, если:

- `python -m src.main course-report --date yesterday --dry-run` не падает;
- создается `reports/course_report_YYYY-MM-DD.json`;
- создается `reports/course_report_YYYY-MM-DD.txt`;
- создается `reports/unmapped_dishes_YYYY-MM-DD.json`;
- отчет группирует заказы не только по `orderNum`;
- одинаковые номера заказов из разных ресторанов не склеиваются;
- блюда определяются через `dish_course_index.json`;
- если индекс не собран — отчет пишет понятную ошибку;
- Telegram-отчет отправляется;
- в Telegram есть:
  - количество проверенных заказов;
  - количество проверенных позиций;
  - количество заказов с нарушениями;
  - список нарушений;
  - количество несопоставленных блюд;
- есть тесты на базовую логику нарушений.

---

# Часть 17. Что не делать

Не делать так:

```python
if "ролл" in dish_name:
    course = "rolls"
```

Это можно оставить только как временный fallback, но основной источник должен быть `dish_course_index.json`.

Не группировать так:

```python
orders[event.order_num].append(event)
```

Не писать “нарушений нет”, если:

- нет индекса блюд;
- нет событий;
- все блюда не распознаны;
- упал запрос к iiko;
- не удалось прочитать журнал.

В этих случаях нужна ошибка диагностики.

---

# Часть 18. Минимальный порядок выполнения для Cursor

Выполнять строго в таком порядке:

1. Убрать `.pyc`-загрузчики из `src/iiko_cloud.py` и `src/iiko_client.py`.
2. Реализовать обычный `IikoCloudClient`.
3. Добавить CLI-команды:
   - `dump-iiko-nomenclature`;
   - `cache-products`;
   - `build-dish-index`.
4. Исправить `CourseResolver`, чтобы он читал `data/dish_course_index.json`.
5. Исправить модель `DishEvent`.
6. Добавить `journal_seq`.
7. Исправить группировку заказов через `OrderKey`.
8. Исправить сортировку событий по `journal_seq`.
9. Исправить алгоритм поиска нарушений.
10. Добавить сохранение JSON/TXT отчетов.
11. Добавить отчет по несопоставленным блюдам.
12. Добавить `--dry-run`.
13. Добавить Telegram-отправку.
14. Добавить тесты.
15. Прогнать проверки.
16. Настроить cron.

---

# Часть 19. Ожидаемый результат

После всех правок ежедневный отчет должен работать так:

```bash
python -m src.main course-report --date yesterday --send-telegram
```

И утром в Telegram должно приходить:

```text
⚠️ Нарушения порядка пробития блюд
Дата: 08.05.2026

Проверено заказов: 312
Проверено позиций: 1840
Заказов с нарушениями: 6
Всего нарушений: 9
Не распознано блюд: 14

1) Хатимаки Московский
Официант: Иван Петров
Заказ: 128

14:18 — Филадельфия — Роллы
14:22 — Суп мисо — Супы ❌

Проблема:
Суп пробит после роллов.
```

Если нарушений нет:

```text
✅ Нарушений порядка пробития блюд не найдено

Дата: 08.05.2026
Проверено заказов: 312
Проверено позиций: 1840
Не распознано блюд: 7
```
