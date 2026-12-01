# Django → FastAPI: скоринг LIDER

 Django собирает признаки из существующих заявок и tracking,
хранит очередь `LeadScoringState`, результат `LeadScore` и обслуживает CRM.
FastAPI вычисляет оценку по версионируемому JSON. Доступа к БД у него нет.
Новые Python-зависимости, ML и брокер не добавлены.

```mermaid
sequenceDiagram
    participant Form as Форма / изменение данных
    participant DB as Django + PostgreSQL
    participant Cron as cron каждые 10 минут
    participant API as FastAPI
    Form->>DB: Заявка + pending в одной транзакции
    Cron->>DB: score_leads --pending --limit 100
    DB->>DB: Зарезервировать попытку и завершить транзакцию
    DB->>API: POST /api/v1/score + Bearer + признаки
    API-->>DB: Балл, приоритет, факторы, версия, hash
    DB->>DB: Проверить ревизию и сохранить ready атомарно
```

## Этапы и выполненные проверки

1. Изучены существующие модели, сигналы, сервисы, очередь и вызовы скоринга.
   Сохранены `LeadScore`, `LeadScoringState`, публичные формы и пути API.
   Извлечение признаков осталось в `apps/analytics/predictors.py`.
2. Из Django вынесен общий движок и конфиг, FastAPI использует тот же движок.
   Сравнение с исходной реализацией на 500 фиксированных случайных наборах
   дало одинаковые баллы, приоритеты и объяснения. Добавлены проверки порогов,
   весов, ограничения 100, новой версии и неправильной конфигурации.
3. Подключены HTTP, сервисная авторизация, тайм-аут, отложенные повторы,
   защита публикации результата ревизией и токеном попытки. Добавлена миграция
   `analytics.0004_scoring_http_metadata`; она применена к рабочей БД.
4. API и карточка показывают версию, устаревание оценки и время повторной попытки.
   Полный Django-прогон: **163 теста, OK, без пропусков, PostgreSQL**.
   Включены права, публичные формы, SLA, идемпотентность, конкурентное назначение,
   медленный HTTP, устаревший ответ, отсутствие HTTP внутри транзакций обоих
   загрузчиков и настоящий JavaScript-клиент против Django HTTP.
   Отдельно транспорт JavaScript: **8 тестов, pass**.
5. FastAPI / общий движок / безопасное обновление crontab: **26 тестов, passed**.
   Были два предупреждения устаревших API установленных Starlette/AnyIO и одно
   предупреждение о невозможности записать pytest-cache в read-only mount.
   В команде ниже кеш отключён. Зависимости из-за этих предупреждений не менялись.
6. Проверка `scripts/verify_scoring_docker.py`: **1 тест, OK**. Реальный контейнер
   FastAPI останавливался и запускался обратно. В отдельной PostgreSQL-базе проверены
   создание через публичный API → очередь без контактов → назначение → успешный
   контакт → квалификация → закрытие → повторное открытие. Во время отказа
   обработка работала, последняя оценка сохранилась; после восстановления
   следующая попытка завершилась `ready`, дубликата оценки нет, SLA не изменился.
   Время наступления повторной попытки в тесте подставлено, ожидания 10 минут нет.
7. `check`, `makemigrations --check --dry-run`,
   `spectacular --validate --fail-on-warn`, `node --check`, `bash -n`: успешно.
   Docker-образ собран, контейнеры обновлены; PostgreSQL и FastAPI — healthy.
   Были временные тайм-ауты Docker Hub, последующая сборка завершилась успешно.
8. Оба cron-скрипта выполнены вручную: **2 ожидающие заявки рассчитаны через HTTP,
   ошибок 0; создано 15 событий SLA/напоминаний; обе команды завершились с кодом 0**.
   Установлен и проверен пользовательский crontab: скоринг раз в 10 минут,
   SLA раз в минуту. Служба cron в окружении агента остановлена; её запуск требует
   sudo-пароля пользователя. Фактический запуск по таймеру пока не подтверждён.

## Правила, веса и версии

Файл: `shared/lead_scoring/config/rules.json`.

- `version`: версия правил, сейчас `1.0`. При изменении весов или порогов
  обязательно повышать версию; прежние конфиги сохранять в Git.
- `features_schema_version`: версия входного контракта, сейчас `1`.
- `priority_thresholds`: `medium=40`, `high=70`.
- `groups`: 16 групп правил. В каждой применяется только первая подходящая
  ступень; `points` задаёт вес, `value` — порог, `otherwise` — последний вариант.
  Итоговая сумма ограничена 100.

При старте сервис валидирует структуру, диапазоны, порядок порогов, известные
признаки и уникальность кодов. При неверном конфиге сервис не запускается.
SHA-256 считается по каноническому JSON: изменение форматирования не меняет hash.
Версия и hash записываются с результатом; автоматического запрета повторно
использовать номер версии нет, поэтому процесс изменения требует увеличения `version`.

Чтобы изменить веса, отредактируйте конфиг, увеличьте `version`, проверьте его
и перезапустите только FastAPI. Каталог конфигурации подключён read-only в контейнер;
пересборка при изменении одного JSON не требуется:

```bash
python3 -c 'from shared.lead_scoring.engine import load_rules; r, h = load_rules(); print(r["version"], h)'
docker compose restart scoring-api
curl --fail http://127.0.0.1:8001/health
```

Конфиг загружается один раз на старт. Уже сохранённые оценки не пересчитываются
из-за изменения файла. Ожидающие заявки получают активную версию при обработке.
Для явного пересчёта одной заявки: `score_leads --lead-id ID`.
Старые результаты сохраняются до успешного нового расчёта.
Снимки политики SLA существующих циклов не меняются. При отсутствии оценки
новый цикл использует согласованный приоритет `medium` из SLA-политики.

## HTTP-контракт и ошибки

- `GET /health`: готовность, версия, hash; 503 при отсутствии загруженных правил.
- `POST /api/v1/score`: `Authorization: Bearer <service-token>`, JSON признаков;
  ответ — `score`, `priority`, `explanation`, `model_name`, `model_version`,
  `rules_hash`, `features_schema_version`.
- OpenAPI: `http://127.0.0.1:8001/docs` и `/openapi.json`.
- Django отправляет только перечисленные в `FEATURE_TYPES` числовые,
  логические признаки и источник заявки. ФИО, телефон, email, домен email,
  текст комментария и сырые tracking-события не отправляются.
- Для совместимости FastAPI принимает прежние дополнительные поля модели
  запроса, однако движок их не использует. Старый URL сохранён; авторизация теперь обязательна.
- Тайм-аут сокета по умолчанию 5 секунд, ответ ограничен 256 KiB.
  Перенаправления и системные HTTP-прокси отключены. Клиент проверяет результат,
  диапазон балла, факторы, согласованность суммы, версию схемы и формат hash.
- Временные ошибки сети, timeout, HTTP 429 и 5xx: всего 3 попытки;
  повтор не ранее чем через 10, затем 20 минут. Реальное выполнение зависит
  от ближайшего запуска cron и очереди. После третьей ошибки — `error`.
- 401/403 → `authentication_failed`, прочие 4xx/redirect → `request_rejected`,
  повреждённый результат → `invalid_response`: автоматического повтора нет.
- В UI нет внутренних исключений или секретов. Последняя оценка остаётся видимой
  с признаком устаревания. Обработка заявки не зависит от успешности скоринга.
- `SCORING_BACKEND=local` явно включает общий локальный движок.
  Автоматического fallback с HTTP на local нет.

В Django API к сохранённой оценке добавлены `calculation_backend`, `rules_hash`,
`features_schema_version`. В состоянии расчёта: `attempt_count`, `next_attempt_at`.
У прежних оценок новые метаданные пусты/null: миграция не приписывает им
несуществовавший hash или backend и не запускает массовый пересчёт.

Блокировки `Lead` удерживаются только при резервировании/публикации попытки.
Сетевой вызов выполняется между транзакциями. Новая ревизия или другой токен
попытки запрещает сохранение запоздавшего ответа. Lease — 300 секунд;
аварийно завершившаяся последняя попытка переходит в `attempts_exhausted`.
Оба загрузчика (`seed_crm_demo`, `generate_traffic`) в HTTP-режиме оставляют
расчёт в очереди после своего commit.

## Запуск

В текущем рабочем окружении миграция, сборка и настройка секретов уже выполнены.
Для нового checkout сначала скопируйте `.env.docker.example` в `.env.docker`
и задайте параметры БД/Django. Затем из корня проекта:

```bash
python3 scripts/configure_scoring.py
docker compose build scoring-api
docker compose up -d db web scoring-api
docker compose exec -T web python manage.py migrate
docker compose exec -T web python manage.py check
curl --fail http://127.0.0.1:8001/health
```

При обновлении `.env.docker` или `.env.scoring` пересоздайте контейнеры:
`docker compose up -d --force-recreate web scoring-api`.

`configure_scoring.py` создаёт случайный общий токен в `.env.scoring` с правами
0600, не печатает его и не заменяет существующий файл. Добавляет только отсутствующие
SCORING-настройки в `.env.docker`. Существующий `SCORING_BACKEND=local` нужно
изменить на `http` явно. Оба env-файла исключены из Git; FastAPI получает
только `.env.scoring`, без реквизитов PostgreSQL. Порт 8001 опубликован на loopback.

## Cron и ручные команды

Расписание дополнено дневными метриками, очисткой tracking/сессий, резервными
копиями, проверкой восстановления и контролем выполнения. Актуальные команды
первого запуска и описание локального обслуживания: [MAINTENANCE.md](MAINTENANCE.md).
Обе задачи скоринга запускаются с `--fail-on-error`.

```bash
# Сначала проверить команды, затем установить расписание:
bash scripts/run_scheduled_job.sh scoring
bash scripts/run_scheduled_job.sh sla
python3 scripts/install_cron.py --dry-run
python3 scripts/install_cron.py
crontab -l
sudo service cron start
```

На обычном Linux cron должен быть также включён при загрузке ОС; управление
службой зависит от init-системы. В данном окружении PID 1 — `codex`, не systemd.
Для запуска службы нужен локальный sudo-пароль; передавать его ассистенту не нужно.

Установщик сохраняет остальные задания и заменяет только блок данного проекта.
Повторный запуск не дублирует блок. Старое отдельное расписание `score_leads`/
`check_lead_sla` требует ручного устранения дубликата перед установкой.
Пользователю cron нужен доступ к Docker. Работает абсолютный путь к проекту,
`docker compose exec -T`, отдельный `flock` на задачу. Повторный параллельный
запуск той же cron-задачи пропускается.

Журналы: `.runtime/scoring.log`, `.runtime/sla.log`; один предыдущий файл `.1`
при ротации после 5 MiB. В логе — дата, ID, ревизия, токен попытки (не секрет
авторизации), backend, версия, длительность, код ошибки и код завершения команды.

```bash
docker compose exec -T web python manage.py score_leads --pending --limit 100 --fail-on-error
# Принудительный пересчёт, сбрасывающий счётчик попыток:
docker compose exec -T web python manage.py score_leads --lead-id 52
docker compose exec -T web python manage.py score_leads --failed --limit 100
docker compose logs --tail 50 scoring-api
tail -n 30 .runtime/scoring.log
```

Cron обрабатывает только готовые к попытке `pending`, без принудительного сброса
задержки. `--fail-on-error` даёт ненулевой код завершения при ошибках в пакете.
`--all` поддерживается как явная массовая операция, в cron не используется.

## Повторение тестов

Host PostgreSQL из Compose доступен на 15433. Node.js нужен для полного теста
фронтенда; если его нет в PATH, задайте `CRM_TEST_NODE=/absolute/path/to/node`.

```bash
DJANGO_ENV_FILE=.env.docker DB_ENGINE=postgres POSTGRES_HOST=127.0.0.1 POSTGRES_PORT=15433 \
  .venv/bin/python manage.py test --settings=config.settings.test_postgres --noinput
docker compose run --rm --no-deps -v "$PWD:/workspace:ro" -w /workspace \
  -e PYTHONPATH=/workspace:/workspace/services/lead_scoring_api scoring-api \
  pytest -q -p no:cacheprovider services/lead_scoring_api/tests tests/scoring
node --check static/crm/js/crm.js
node tests/crm/transport.test.cjs
```

Следующая отдельная проверка **кратковременно останавливает scoring-api**;
запускайте её в окружении разработки. Используется база `test_lider_scoring_docker`,
которая создаётся и удаляется Django; рабочие заявки тест не создаёт и не меняет.

```bash
DJANGO_ENV_FILE=.env.docker DB_ENGINE=postgres POSTGRES_HOST=127.0.0.1 POSTGRES_PORT=15433 \
  .venv/bin/python scripts/verify_scoring_docker.py
```

Проверки GitHub Actions, визуальная проверка браузером, нагрузочное тестирование
и автозапуск после перезагрузки ОС в этом этапе не выполнялись. Это по-прежнему
development Compose с Django runserver; production-развёртывание не входит в этап.

## Изменённые файлы этого этапа

- `shared/__init__.py`, `shared/lead_scoring/{__init__.py,engine.py,validation.py,config/rules.json}`.
- `services/lead_scoring_api/{Dockerfile,app/main.py,app/scoring.py,app/schemas.py,tests/test_api.py}`.
- `apps/analytics/{predictors.py,scoring_client.py,services.py,models.py,api/serializers.py}`.
- `apps/analytics/{migrations/0004_scoring_http_metadata.py,management/commands/score_leads.py,test_scoring_http.py}`.
- `apps/analytics/management/commands/generate_traffic.py`.
- `apps/leads/{management/commands/seed_crm_demo.py,test_demo_seed.py,test_migrations.py}`.
- `static/crm/js/crm.js`, `config/settings/{base.py,test_postgres.py}`.
- `scripts/{configure_scoring.py,install_cron.py,run_scheduled_job.sh,verify_scoring_docker.py}`.
- `tests/scoring/{test_rules.py,test_cron.py}`, `ops/cron/lider-crm.example`.
- `compose.yaml`, `.env.docker.example`, `.gitignore`, `.github/workflows/ci.yml`.
- `README.md`, `CRM_INTEGRATION.md`, `DEMO_DATA.md`, `SCORING_INTEGRATION.md`.
- Локально: `.env.docker` дополнен настройками, `.env.scoring` создан; оба не коммитятся.

Другие изменения CRM/шаблонов, уже находившиеся в рабочем дереве до этого этапа,
сохранены. Git commit не создавался.
