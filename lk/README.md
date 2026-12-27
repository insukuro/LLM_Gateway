# Личный кабинет LLM Gateway

Бэкенд личного кабинета предоставляет HTTP API для работы с языковыми моделями через корпоративный шлюз. Пользователь ведёт личные чаты, прикладывает документы и выбирает модель. Администратор управляет доступом, просматривает расход токенов, инциденты и журнал действий.

Личный кабинет проверяет права пользователя, извлекает текст из вложений и передаёт запрос в Router. Исходные файлы остаются внутри ЛК. Router отвечает за выбор модели в режиме `auto` и взаимодействие с DLP и провайдерами моделей.

## Как устроен сервис

| Компонент | Назначение |
| --- | --- |
| API на FastAPI | Принимает запросы клиента, проверяет сессии и права доступа |
| PostgreSQL | Хранит пользователей, роли, переписку, задания на отправку и данные отчётов |
| Redis | Хранит сессии и кэш прав. Отдельный экземпляр Redis принимает события Router |
| Фоновый обработчик `worker` | Отправляет запросы в Router и сохраняет ответы, даже если пользователь закрыл вкладку |
| OCR | Извлекает текст из документов и изображений в контейнере без доступа к сети |

## Локальный запуск

Для запуска нужны Docker Compose с поддержкой `!override` и OpenSSL с поддержкой `-addext`. Запустите стенд из корня репозитория.

```sh
cd lk
sh start.sh
```

При первом запуске скрипт создаёт конфигурацию, сертификат и учётную запись владельца. Он собирает образы, применяет миграции и проверяет доступность API по HTTPS. Повторный запуск сохраняет пользователей и историю чатов.

**Локальный стенд использует заглушку Router.** Она возвращает фиксированные ответы и имитирует события DLP. Для проверки используйте синтетические данные.

[Swagger UI](https://localhost:8443/docs) · [Проверка API](https://localhost:8443/health/live) · [Схема OpenAPI](https://localhost:8443/openapi.json) · [Сценарии ручного тестирования](MANUAL_TESTS.md)

### Управление стендом

Команды выполняются из каталога `lk`.

| Команда | Назначение |
| --- | --- |
| `docker compose ps` | Показать состояние сервисов. Задача `events-init` завершается после создания группы Redis |
| `docker compose down` | Остановить сервисы и сохранить тома. После перезапуска потребуется войти заново |
| `sh backup.sh` | Сохранить дамп PostgreSQL в `.local`. Дамп не включает Redis и файлы в очереди OCR |
| `sh start.sh configure` | Создать `.env` и сертификат. Существующий `.env` защищён от перезаписи |
| `sh start.sh cert` | Выпустить новый сертификат. Для работающего API затем выполните `docker compose restart api` |
| `sh start.sh local-admin` | Создать владельца на пустой базе после миграций. Файл `.local/admin.txt` должен отсутствовать |

## Проверка входа в Swagger

1. Откройте [Swagger UI](https://localhost:8443/docs). Браузер может предупредить о самоподписанном сертификате. Используйте именно localhost, поскольку Origin сравнивается целиком.
2. Выполните POST /api/v1/auth/login. В файле `.local/admin.txt` первая строка содержит username, вторая — временный пароль. Не передавайте этот файл другим людям.
3. Выполните GET /api/v1/auth/csrf. Скопируйте значение csrf_token в заголовок X-CSRF-Token для POST /api/v1/auth/password. Укажите old_password и отличный от него new_password. На стенде принято 12–256 символов.
4. После ответа 204 войдите заново с новым паролем, удалите файл временного пароля и запросите новый CSRF-токен.
5. Создайте чат через POST /api/v1/chats с заголовком X-CSRF-Token и телом `{"title":"Тест"}`. Ожидается 201. Сохраните chat_id для следующих запросов.
6. Проверьте GET /api/v1/models. Для POST /api/v1/chats/{chat_id}/requests задайте X-CSRF-Token и тело из примера ниже. Новый запрос требует нового уникального request_id.

```json
{
  "request_id": "demo-001",
  "text": "Привет",
  "attachment_ids": [],
  "model_preference": {"mode": "required", "model_id": "demo-model"}
}
```

7. Первый ответ имеет статус HTTP 202. Опросите GET /api/v1/requests/demo-001 до результата done, failed или blocked. Проверьте GET /api/v1/chats/{chat_id}/messages. Повтор той же команды с тем же ID возвращает 200. Попытка изменить команду с этим ID даёт 409. После потери результата Router возвращается 410.
8. Для автоматического выбора передайте `{"mode":"auto"}` в model_preference. До 20 сообщений завершённых ходов попадают в контекст. Лимит текста вместе с историей составляет 64 KiB в UTF-8. Если он превышен, запрос отклоняется целиком.

## Три сценария локальной демонстрации

Повторите шаги 6 и 7 с разными request_id и выбранным model_id. Заглушка определяет исход только по названию модели. Можно использовать один и тот же синтетический текст.

| model_id | Результат | Что появится в отчётах |
| --- | --- | --- |
| demo-model | done, «Ответ локальной заглушки» | 1 входной и 1 выходной токен |
| demo-block | blocked, DLP_POLICY | Инцидент block, модель не вызывалась |
| demo-mask-error | failed, PROVIDER_ERROR | Инцидент mask и один запрос с неизвестным расходом |

Через несколько секунд откройте GET /api/v1/admin/usage и GET /api/v1/admin/alerts с фильтром chat_id. Для нового чата после этих трёх запросов ожидаются 3 операции, 2 инцидента и 1 неизвестный расход. Повтор того же ID с той же командой не увеличит счётчики. В режиме auto приоритет у demo-model.

## Пользователи и роли

Войдите администратором и смените временный пароль. Создайте роль через POST /api/v1/admin/roles, например такую.

```json
{
  "name": "Пользователь",
  "position": 10,
  "permissions": {
    "chat.create": "allow",
    "chat.read_own": "allow",
    "chat.send": "allow",
    "chat.delete": "allow",
    "attachment.upload": "allow",
    "attachment.delete": "allow",
    "model.use": "allow",
    "model.auto": "allow"
  }
}
```

В POST /api/v1/admin/users укажите username, temporary_password и role_ids с ID созданной роли. Роль @everyone добавляется автоматически. Для изменения роли возьмите ETag из GET /api/v1/admin/roles и отправьте его с кавычками в If-Match. При 412 перечитайте список. PUT исключений заменяет весь список для ресурса. Права кэшируются в Redis на пять минут с проверкой общей и пользовательской версий в базе при каждом обращении. Для отключённого пользователя сессия становится недействительной.

## Настройки

Параметры окружения описаны в [.env.example](.env.example). Для подключения внешнего Router и Redis предусмотрен [compose.external.yaml](compose.external.yaml).

- При первом запуске `sh start.sh` генерирует случайные POSTGRES_PASSWORD, APP_PASSWORD и ROUTER_TOKEN в .env. Не публикуйте .env, .tls и .local. Compose формирует DATABASE_URL для psycopg и REDIS_URL для временного Redis. Порты хоста 55439 и 56379 слушают только loopback.
- PUBLIC_ORIGIN задаёт допустимый HTTPS-источник. LOCAL_DOCS включает локальный Swagger. Для закрытого стенда отключите его.
- DEMO допускает true и false. При true лимит составляет 100 000 символов пользовательского текста на все чаты одной учётной записи. Списание происходит при сохранении запроса. Текст приложенных файлов учитывается при каждой отправке, история и ответы в лимит не входят.
- Заглушка доступна на http://127.0.0.1:58001. Compose направляет API и worker в http://router-stub:8000. При запуске вне Compose задайте ROUTER_BASE_URL и ROUTER_TOKEN. Для GET /v1/models, POST /v1/requests и GET /v1/requests/{request_id} передайте Authorization Bearer с ROUTER_TOKEN и X-Actor-Id. Для повторов заглушка хранит в Redis отпечаток команды и синтетический результат до суток. Текст переписки и вложений в Redis не записывается. Получить ответ у заглушки можно 10 минут. Результат, уже сохранённый в ЛК, остаётся в истории.

## Работа с файлами

1. В Swagger отправьте файл через POST /api/v1/chats/{chat_id}/attachments. Нужны заголовок X-CSRF-Token и поле file. Сохраните attachment_id.
2. Опрашивайте GET /api/v1/chats/{chat_id}/attachments/{attachment_id}. Состояние ready означает, что текст удалось извлечь. При failed частичный текст недоступен.
3. Передайте до четырёх ID из этого чата в attachment_ids. Для сообщения с файлом можно оставить text пустым. В следующий ход текст вложения не переносится.

Форматы TXT в UTF-8, DOCX, PDF, PNG и JPEG. Ограничения на стенде составляют 10 МиБ на файл, 20 мегапикселей на изображение, 20 страниц PDF, 50 МиБ распакованного DOCX и 60 секунд на обработку. Для DOCX число страниц проверяется по метаданным и явным разрывам страниц. Точной разбивки на страницы без рендеринга Word нет. Локальный лимит в 20 загрузок в минуту на пользователя и OCR_CONFIDENCE=70 выбраны предварительно. Для другого порога задайте OCR_CONFIDENCE в .env и пересоздайте ocr.

## События и аудит

В Compose работают два Redis. cache хранит временные данные ЛК. events-redis имитирует общий поток gateway:events:v2, а events-init создаёт группу lk-events. У потока есть отдельный том с AOF. Процесс events подтверждает запись после фиксации PostgreSQL. Внешний стенд потребует отдельного EVENTS_REDIS_URL с TLS, правами группы и сертификатами.

- GET /api/v1/admin/usage принимает group_by со значениями none, user и chat. GET /api/v1/admin/alerts возвращает инциденты без текста. Оба метода поддерживают фильтры user_id, chat_id и временной интервал от from включительно до to исключительно.
- GET /api/v1/admin/chats/{chat_id}/messages требует admin.access, отдельно выданного chat.read_any и X-Audit-Reason со значением SECURITY_REVIEW, SUPPORT_CASE или COMPLIANCE. Первый администратор по умолчанию не получает chat.read_any. Если журнал недоступен, метод отвечает 503 без текста.
- Только на сервере доступен сброс счётчика. Команда `docker compose run --rm manage python -m app.maintenance reset-demo UUID_ВЛАДЕЛЬЦА UUID_ПОЛЬЗОВАТЕЛЯ` записывает действие в аудит.
- Для регламентной очистки предусмотрена команда `docker compose run --rm manage python -m app.maintenance cleanup`. Удаляет содержимое завершённых чатов старше 30 дней, просроченные вложения, аудит, расход и инциденты через 90 дней, записи об ошибочных событиях через 7 дней. Контейнер `retention` выполняет ту же команду с флагом `--watch` раз в час. Установка cron на компьютере не нужна.

### Служебные операции владельца

Ни одна из этих команд не выполняется при запуске. Для изменения полномочий нужен доступ к контейнеру manage. Все действия записываются в журнал. Замените UUID_ВЛАДЕЛЬЦА идентификатором из GET /api/v1/auth/me.

- `docker compose run --rm manage python -m app.maintenance grant-history UUID_ВЛАДЕЛЬЦА` выдаёт право chat.read_any защищённой роли owner. Для чтения укажите причину в заголовке `X-Audit-Reason`.
- `docker compose run --rm manage python -m app.maintenance revoke-history UUID_ВЛАДЕЛЬЦА` отзывает право у этой роли.
- `docker compose run --rm manage python -m app.maintenance recover-owner UUID_ВЛАДЕЛЬЦА` запрашивает новый временный пароль без отображения в терминале, завершает прежние сессии и требует сменить пароль после входа.

## Навигация по коду

Начните с [main.py](backend/app/main.py). В функции `create_app` видно, какие обработчики подключены к FastAPI. В [api](backend/app/api) собраны HTTP-обработчики, в [workers](backend/app/workers) — доставка ответов, обработка событий и очередь OCR. Команды владельца и очистка базы собраны в [maintenance.py](backend/app/maintenance.py). Остальные модули в [app](backend/app) используются несколькими частями приложения.

### Как проходит сообщение

1. [api/requests.py](backend/app/api/requests.py) принимает сообщение в функции `submit`. Сначала проверяет права, чат и повторный `request_id`. Пока Router возвращает каталог моделей, транзакция базы закрыта. Перед сохранением сервер повторяет проверки.
2. [messages.py](backend/app/messages.py) загружает историю, сохраняет запрос и сообщение пользователя. После фиксации транзакции API отвечает `202`.
3. [workers/delivery.py](backend/app/workers/delivery.py) выбирает запрос из базы, отправляет его в Router и сохраняет ответ. Функция `tick` выполняет один шаг. Принятый запрос проверяется через GET.
4. [api/requests.py](backend/app/api/requests.py) возвращает результат через `get_result`. Расход и инциденты приходят отдельно через [workers/events.py](backend/app/workers/events.py).

### Где менять другие функции

| Задача | Файлы |
| --- | --- |
| Вход, пароли и сессии | [api/auth.py](backend/app/api/auth.py), [accounts.py](backend/app/accounts.py) |
| Проверка прав | [access.py](backend/app/access.py), [api/common.py](backend/app/api/common.py) |
| Пользователи, роли и исключения | [api/users.py](backend/app/api/users.py), [api/roles.py](backend/app/api/roles.py), [api/overrides.py](backend/app/api/overrides.py) |
| Чаты и история | [api/chats.py](backend/app/api/chats.py), [messages.py](backend/app/messages.py) |
| Файлы и распознавание | [api/files.py](backend/app/api/files.py), [workers/ocr.py](backend/app/workers/ocr.py), [ocr/extract.py](ocr/extract.py) |
| Журнал и отчёты | [api/admin.py](backend/app/api/admin.py), [api/reports.py](backend/app/api/reports.py) |
| Форматы данных | [schemas.py](backend/app/schemas.py), [event_schemas.py](backend/app/event_schemas.py) |
| Интеграция и локальная заглушка | [router_client.py](backend/app/router_client.py), [router_stub.py](backend/app/router_stub.py) |
| Настройки и обслуживание | [settings.py](backend/app/settings.py), [maintenance.py](backend/app/maintenance.py) |
| База и проверки | [Миграции](backend/migrations/versions), [тесты](backend/tests) |

## Проверки

В каталоге `lk` выполните `sh check.sh`. Нужны uv, Python 3.12, Docker Compose с поддержкой !override и подготовленные локальные настройки. Скрипт собирает образы, запускает проверку OCR, Ruff, mypy для backend и pytest. Интеграционные тесты создают отдельные базы и используют Redis DB 14. Сквозной тест поднимает временный проект Compose, проверяет три сценария, доставку после перезапуска Redis и отсутствие тестовых секретов в журналах. После проверки он удаляет только временный проект и его тома.

Для быстрой проверки без Docker выполните в `backend` команду `uv run --frozen python -m pytest -q`. Интеграционные сценарии будут пропущены.
