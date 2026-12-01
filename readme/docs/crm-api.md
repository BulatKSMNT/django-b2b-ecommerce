# API для страниц CRM

Префикс: **`/api/v1/crm/`**. Существующий `/api/v1/` продолжает работать.
Модели и сервисы обработки общие с прежним API. Для SLA применяются миграции
`leads.0005` и `leads.0006`; [правила SLA и напоминаний](sla-reminders.md).
Swagger: `/api/docs/`, OpenAPI: `/api/schema/`, группа **CRM**.

CRM принимает и возвращает JSON. Используются существующие SessionAuthentication
и BasicAuthentication. Для сессионных POST/PATCH нужен `X-CSRFToken`; вход —
существующая форма `/accounts/login/`. Все endpoints требуют активного сотрудника
или активного суперпользователя. Роли: `manager`, `supervisor`, `administrator`.

## Страницы и диалоги

Все пути в таблицах относятся к `/api/v1/crm/`.

| Страница / блок | GET | Контракт и доступ |
|---|---|---|
| Текущий сотрудник | `/me/` | Идентификаторы, имя, роль, доступность и разрешения |
| Дашборд | `/dashboard/` | Счётчики доступных заявок, очередь и непрочитанные уведомления |
| Заявки | `/leads/` | Менеджер видит свои; руководитель/администратор — все |
| Общая очередь | `/queue/` | Новые неназначенные заявки без контактов; доступна всем сотрудникам |
| Карточка | `/leads/{id}/` | Прежние поля, товарные снимки, скоринг, текущий цикл, доступные действия |
| Таймлайн | `/leads/{id}/timeline/` | Журнал действий с вложенными комментариями и контактами |
| Комментарии | `/leads/{id}/comments/` | Внутренние заметки, автор, цикл, дата |
| Контакты | `/leads/{id}/interactions/` | Канал, направление, результат, описание и время |
| Поведение | `/leads/{id}/behavior/` | Прямые события заявки и безопасная выборка tracking за 30 дней до её создания |
| Скоринг | `/leads/{id}/score/` | Сохранённый `LeadScore`; GET не запускает расчёт |
| Команда | `/team/` | Сотрудники и загрузка; руководитель/администратор |
| Выбор ответственного | `/employees/assignable/` | Активные доступные сотрудники; руководитель/администратор |
| Уведомления | `/notifications/` | Только собственные уведомления по доступным заявкам |
| Текущий SLA | `/sla-policies/current/` | Последняя версия; руководитель/администратор |
| Справочники | `/dictionaries/` | Статусы, источники, роли, каналы, результаты и виды событий |

Карточка и все её вложенные endpoints одинаково проверяют права. Менеджеру чужая
заявка возвращает `404`, даже при прямом запросе. Список команды и настройки SLA
возвращают менеджеру `403`. Недоступные сотрудники сохраняются в `/team/` для
контроля существующих назначений, но исключаются из `/employees/assignable/`.

## Пагинация, фильтры, поиск, сортировка

Все списки, включая вложенные ресурсы, очередь, команду и выбор сотрудника:

```json
{"count": 42, "next": "http://localhost:8000/api/v1/crm/leads/?page=2", "previous": null, "results": []}
```

`page` — от 1; `page_size` — от 1 до 100, по умолчанию 20.
`search` — строка до 200 символов. `ordering` — поля через запятую,
`-` означает убывание. Для устойчивой пагинации добавляется сортировка по ID;
пустые значения сортируемых полей идут последними.

У всех списков есть `created_from` и `created_to` — включительные границы времени
создания записи в ISO 8601. Для команды это дата создания профиля сотрудника.
Для поведения это время tracking-события; для связи через профиль/visitor
дополнительно применяется окно до создания заявки.
Если указаны обе границы, конец не может быть раньше начала.

| Список | Дополнительные фильтры | Поиск | Разрешённая сортировка |
|---|---|---|---|
| `/leads/` | `status`, `source`, `priority`, `assignee_id`, `unassigned`, `overdue`, `warning`, `attention`, `awaiting_response`, `next_action_before`, `next_action_overdue`, `next_action_warning`, `next_action_today` | ФИО, телефон, email, комментарий клиента, только в доступных заявках | `id`, `created_at`, `updated_at`, `status`, `source`, `next_action_at`, `score` |
| `/queue/` | `source` | Только точный номер, например `42` или `#42` | `id`, `created_at`, `source` |
| `comments/` | `cycle_id`, `author_id` | Текст комментария | `id`, `created_at` |
| `interactions/` | `cycle_id`, `author_id`, `channel`, `direction`, `result` | Описание контакта | `id`, `created_at`, `occurred_at` |
| `timeline/` | `cycle_id`, `kind` | Вид события, причина открытия, результат закрытия, следующее действие | `id`, `created_at` |
| `behavior/` | `kind` | Имя маршрута страницы или название товара | `id`, `occurred_at`, `kind` |
| `/team/` | `role`, `is_active`, `is_available` | Логин, имя, фамилия | `id`, `username`, `created_at`, `assigned_count`, `open_count`, `overdue_count`, `warning_count`, `awaiting_response_count`, `due_today_count`, `next_action_overdue_count` |
| `/employees/assignable/` | Нет | Логин, имя, фамилия | `id`, `username`, `created_at` |
| `/notifications/` | `unread`, `kind`, `lead_id` | Технический вид события | `id`, `created_at`, `read_at` |

По умолчанию сортировка — `-created_at`, для контактов и поведения — `-occurred_at`,
для очереди — `created_at`, для сотрудников — `username`.
Флаги передаются как `true`/`false`; `overdue` означает невыполненный срок SLA
текущего открытого цикла; `warning` — срок в окне предупреждения до просрочки.
Заявка может одновременно иметь просроченный ответ и предупреждение о закрытии.
`next_action_before` фильтрует срок следующего действия; `next_action_overdue`
и `next_action_warning` проверяют его отдельно от SLA, только у открытых заявок.
`priority` фильтрует текущий `LeadScore`, а `sla.priority` отражает приоритет,
сохранённый при открытии цикла; они могут различаться после пересчёта score.
`attention` объединяет предупреждения и просрочки SLA и следующего действия.
`awaiting_response` означает открытый цикл без исходящей попытки;
`next_action_today` — действие открытой заявки в текущих календарных сутках
часового пояса Django. Отрицательное значение флага выбирает дополнение
в пределах доступных пользователю заявок.
`assignee_id` и `author_id` — ID пользователя, а не `EmployeeProfile`.

Неизвестные поля, повтор одного query-параметра, недопустимое поле сортировки,
неверные типы/перечисления и размеры страницы возвращают `400`. Несуществующая
страница — `404`. Фильтр не расширяет область доступа. Очередь не ищет по контактам,
скорингу или свободному тексту и не позволяет сортировать по скрытым полям.

## Текущий сотрудник, дашборд и команда

`/me/`:

```json
{
  "employee_id": 3,
  "user_id": 7,
  "username": "manager",
  "first_name": "Иван",
  "last_name": "Иванов",
  "role": "manager",
  "is_available": true,
  "permissions": {
    "view_team": false,
    "assign_leads": false,
    "manage_sla": false,
    "manage_employees": false
  }
}
```

У суперпользователя без профиля сотрудника `employee_id=null`, роль `administrator`,
`is_available=false`. Управление сотрудниками остаётся в существующем
`/api/v1/employees/`; новые endpoints чтения не предоставляют способ повысить свою роль.

`/dashboard/` принимает только `created_from`, `created_to`. Возвращает:

- `generated_at` и принятые границы периода;
- `leads`: `total`, `open`, `completed`, `canceled`, `sla_overdue`, `sla_warning`,
  `next_action_overdue`, `next_action_warning`, `awaiting_response`,
  `requires_attention`, `created_today`, `next_actions_today`;
- `by_status`: счётчик для каждого значения статуса;
- `queue_count`: размер общей безопасной очереди;
- `unread_notifications`: число собственных доступных непрочитанных уведомлений.

Период применяется к дате создания доступных заявок в `leads` и `by_status`.
Очередь и уведомления отражают текущее состояние без ограничения этим периодом.
На менеджерском дашборде нет агрегатов по чужим назначенным заявкам.

`/team/` расширяет представление сотрудника полями `user_is_active`,
`assigned_count` (все назначенные заявки), `open_count`, `overdue_count` (SLA).
Дополнительно: `warning_count` (SLA), `awaiting_response_count`, `due_today_count`
и `next_action_overdue_count`. Считаются заявки, а не строки истории или циклы.
`is_active` относится к профилю сотрудника; `user_is_active` — к аккаунту Django.

## Карточка и действия

Карточка сохраняет существующие контактные поля, `items`, `score`, `assignee_id`,
`version`, `next_action`, `next_action_at` и добавляет:

- `scoring`: `state` (`missing`/`pending`/`ready`/`error`), наличие результата,
  признак устаревшего результата и сведения о последнем запросе расчёта;
  доступно также в списке. Сохранённый `score` не удаляется при ошибке пересчёта;
- `sla`: актуальные состояния сроков и приоритет последнего цикла; доступно
  также в списке и очереди, включая результат сроков закрытой заявки;
- `next_action_reminder`: редакция, срок, время предупреждения и состояние
  следующего действия; доступно также в списке;
- `current_cycle`: открытый цикл со сроками, снимком политики, `first_response_at`
  (первая исходящая попытка) и `first_contact_at` (первый успешный контакт);
  `null`, если открытого цикла нет;
- `available_actions`: логические поля `claim`, `assign`, `transition`, `reopen`,
  `add_comment`, `register_interaction`, `set_next_action`;
- `available_transitions`: допустимые цели с `status`, `label`, `requires_result`.

Например, для назначенной менеджеру заявки:

```json
{
  "available_actions": {
    "claim": false,
    "assign": false,
    "transition": true,
    "reopen": false,
    "add_comment": true,
    "register_interaction": true,
    "set_next_action": true
  },
  "available_transitions": [
    {"status": "in_progress", "label": "В работе", "requires_result": false},
    {"status": "canceled", "label": "Закрыта без успеха", "requires_result": true}
  ]
}
```

Очередь содержит только `id`, `source`, `status`, `created_at`, `version`, `sla` и
`available_actions` с двумя флагами `claim`, `assign`. Недоступный для назначения
сотрудник получает `claim=false`. Контактные данные появляются после успешного
захвата и получения разрешённой карточки. Сводка `sla` в очереди не содержит
снимка score, клиентских контактов, текста следующего действия или комментариев.

Доступные действия — подсказка для интерфейса на момент чтения. При записи права,
статус, контакт, доступность ответственного и версия снова проверяются сервисом
в транзакции. После конфликта карточку следует перечитать.

| Метод и путь | JSON помимо `expected_version` |
|---|---|
| `POST /leads/{id}/claim/` | Нет; `expected_version` необязателен |
| `POST /leads/{id}/assign/` | `assignee_id`; только руководитель/администратор |
| `POST /leads/{id}/transition/` | `status`; для закрытия дополнительно `result` |
| `POST /leads/{id}/reopen/` | `reason` |
| `POST /leads/{id}/comments/` | `text` |
| `POST /leads/{id}/interactions/` | `channel`, `direction`, `result`, `description`, необязательное `occurred_at` |
| `PATCH /leads/{id}/next-action/` | `next_action`, `next_action_at`; оба поля обязательны |

Каждое действие над заявкой требует `Idempotency-Key` длиной 1–128 символов.
`expected_version` обязателен, кроме `claim`. Передаются исходные версия и ключ при
повторе запроса. Область ключа — сотрудник + заявка, общая для старого и CRM API.
Ответ `200` — квитанция `{lead_id, version, status, assignee_id, cycle_id, event_id, resource_id}`.
Новая операция увеличивает версию; повтор возвращает сохранённый результат без
новой истории, контакта, комментария или уведомления. Тот же ключ с другим действием
или параметрами возвращает `409`.

`transition` использует существующие `change_status` и `close_lead`: обычные цели —
`in_progress`, `contacted`, `qualified`; закрывающие — `completed`, `canceled`.
Переход в `contacted` требует успешный контакт текущего цикла; успешное закрытие —
квалификацию и результат; отрицательное — непустую причину в `result`.
`result` не принимается для обычного перехода. Назначение и повторное открытие
выполняются только отдельными операциями. В истории остаются прежние виды
`change_status`/`close`, отдельные дублирующие события `transition` не создаются.

Общий `PATCH /leads/{id}/` и `PUT /leads/{id}/` запрещены (`405`).
Неизвестные или неизменяемые поля тела отвергаются (`400`), в том числе попытка
добавить `status`/`assignee_id` к обновлению следующего действия.
Полные правила циклов и временных полей: [документация сервисов](lead-management.md).

## Таймлайн, поведение и скоринг

`timeline/` выдаёт ровно одну запись на `LeadEvent`: `id`, `cycle_id`, `actor_id`,
`kind`, `data`, `version`, `reminder_revision`, `created_at`. Для соответствующих событий добавляются
`comment` или `interaction` с полным содержимым; иначе эти поля равны `null`.
Ключи идемпотентности, хеши и сохранённые ответы не выдаются и не участвуют в поиске.
Импорт старых заявок не порождает искусственный таймлайн.

`behavior/` объединяет `PageVisit` и разрешённые `UserEvent`. Прямые события
с `UserEvent.lead_id` данной заявки доступны независимо от наличия профиля/visitor,
включая её создание; будущие записи исключены. Дополнительная история посещений
и событий без привязки к заявке выбирается по профилю либо гостевому visitor
(только записи без профиля), за 30 дней до создания заявки включительно.
Без обоих идентификаторов доступна только прямая история. Запрос не расширяет
область доступа; `association` поясняет основание связи: `lead`, `profile`, `visitor`.
Исключены события, связанные с другой заявкой, авторизация/регистрация и посещения
`/admin/`, `/api/`, `/accounts/`, `/leads/`, `/crm/`.

Поля: `id`, `kind`, `occurred_at`, `product_id`, `product_name`, `route_name`,
`duration_ms`, `association`. Идентичность строки — пара **`(kind, id)`**, поскольку посещения
страниц и события хранятся в разных таблицах. Для страниц `kind=page_view`, вместо
сырого URL выводится имя Django-маршрута. Для события товара выводится его название.
Не выдаются сырые пути, query string, referer, IP, cookie, user-agent и metadata.

`score/` сохраняет прежние поля оценки: `score`, `priority`, `priority_label`,
`model_name`, `model_version`, `features`, `explanation`, `predicted_at`, `lead_id`.
Добавлено `scoring`, как в карточке. При отсутствии результата возвращается
`404` в общем формате ошибок с `error.details.scoring`: так различаются отсутствие,
ожидание и ошибка расчёта. При наличии прежнего результата во время пересчёта
или после ошибки — `200`, прежний результат и `scoring.is_stale=true`.
GET не запускает вычислений. Подробные состояния, показатели и запуск расчётов:
[существующие данные CRM](crm-existing-data.md).

## Уведомления и SLA

`POST /notifications/{id}/read/` принимает пустое тело и возвращает уведомление.
Повтор сохраняет первое `read_at`. `POST /notifications/read-all/` также принимает
пустое тело и возвращает `{"updated_count": 5}`; повтор без новых уведомлений — `0`.
Обе операции относятся только к текущему получателю и доступным ему заявкам.
После переназначения старому менеджеру уведомления больше не выдаются и не
отмечаются массовой операцией. Массовая операция блокирует заявки в порядке ID
и повторно проверяет доступ; фильтры списка её область не изменяют.

`GET /sla-policies/current/` возвращает максимальную версию политики.
`POST /sla-policies/` принимает `response_minutes`, `resolution_minutes` и создаёт
новую версию (`201`). Поле `version` вычисляется сервером и не принимается в теле.
Диапазон: `1 <= response_minutes <= resolution_minutes <= 525600`.
Необязательные поля: `default_priority` (`low`/`medium`/`high`),
`priority_overrides` (сроки по приоритетам), `warning_percent` (целое 1–99).
Если приоритет по умолчанию и процент не переданы, они наследуются из предыдущей
политики; отсутствующий `priority_overrides` означает `{}` и общие сроки для всех.
Новая политика действует на новые циклы; прежние сроки не меняются.
Для прочтения уведомлений отдельный ключ не нужен; создание политики сохраняет
прежний контракт версий, каждый успешный POST создаёт очередную версию.

Фоновые события: `sla_response_warning`, `sla_response_overdue`,
`sla_resolution_warning`, `sla_resolution_overdue`, `next_action_warning`,
`next_action_overdue`. Они входят в справочник `event_kinds` и фильтры уведомлений
и таймлайна. [Примеры политики, сводок и правила дедупликации](sla-reminders.md).

`/dictionaries/` возвращает списки `{value, label}`: `statuses`, `sources`,
`priorities`, `roles`, `channels`, `directions`, `interaction_results`,
`event_kinds`, `behavior_kinds`. Справочники не являются разрешением на действие:
для кнопок переходов нужно использовать карточку.

## Единый формат ошибок

```json
{
  "error": {
    "code": "validation_error",
    "message": "Проверьте параметры запроса.",
    "details": {"expected_version": ["Обязательное поле."]}
  }
}
```

`details` — объект/массив ошибок валидации либо `{}`. Структура одинакова для ошибок
полей, JSON parsing, CSRF/прав, неизвестного маршрута, метода и конфликта версии.
Ошибки внутри приложения журналируются; клиент получает общий `500` без traceback
и сведений о БД. Старые endpoints сохраняют свой прежний формат ошибок.

| HTTP | `error.code` |
|---|---|
| 400 | `validation_error` |
| 401 | `not_authenticated` |
| 403 | `permission_denied` |
| 404 | `not_found` |
| 405 | `method_not_allowed` |
| 406 | `not_acceptable` |
| 409 | `conflict` |
| 415 | `unsupported_media_type` |
| 429 | `throttled` |
| 500 | `internal_error` |

При `409` прочитайте актуальную карточку и используйте новый ключ для нового
согласованного действия. При потере сетевого ответа повторите исходные тело и ключ.

## Запуск и проверка

Если миграции этапов 1–5 ещё не применены:

```bash
docker compose exec -T web python manage.py migrate
```

Для этого этапа дополнительных миграций или зависимостей нет. Проверки:

```bash
.venv/bin/python manage.py test apps.leads.test_crm --noinput
docker compose exec -T web python manage.py test --settings=config.settings.test_postgres --noinput
.venv/bin/python manage.py check
.venv/bin/python manage.py makemigrations --check --dry-run
.venv/bin/python manage.py spectacular --validate --fail-on-warn --file /tmp/lider-crm-schema.yaml
```

Тесты PostgreSQL используют отдельную базу `test_lider_lead_management`.
Отчёт фактических проверок — в [этапах реализации](lead-management-stages.md).
