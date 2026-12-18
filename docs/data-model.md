# Модель данных и проверка 3НФ

Модель охватывает 16 таблиц схемы `core` и три таблицы схемы `audit`. Служебные записи о [миграциях и начальной загрузке](../db/README.md) хранятся отдельно в схеме `meta`.

## Таблицы и ключи

Первым указан первичный ключ, после «или» — альтернативный. Стрелки обозначают внешние ключи. Пометка «норм.» означает сравнение без учёта регистра и крайних пробелов. Имена портов и инвентарные номера чувствительны к регистру. Таблицы без префикса относятся к схеме `core`.

| Отношение | Потенциальные ключи | Атрибуты и внешние связи |
|---|---|---|
| app_users | id или username (норм.) | password_hash, full_name, role_code, is_active, created_at |
| login_sessions | token_hash | user_id → app_users, expires_at |
| locations | id или (parent_id, name норм.) | parent_id → locations, name, is_active. Корень образует общую область имён |
| manufacturers | id или name (норм.) | name, is_active |
| device_types | id или name (норм.) | name, is_active |
| device_models | id или (manufacturer_id, name норм.) | manufacturer_id → manufacturers, device_type_id → device_types, name, description, is_active |
| devices | id или inventory_number | serial_number, name, model_id → device_models, location_id → locations, responsible_user_id → app_users, lifecycle_status, technical_condition, purchase_date, commissioned_date, created_at, updated_at, row_version |
| interfaces | id или (device_id, name) | device_id → devices, name, kind, connector_type, mac_address, speed_mbps, is_archived |
| network_links | id | label, medium, created_at, created_by → app_users, comment |
| link_ports | interface_id или (link_id, side) | interface_id → interfaces, link_id → network_links, side |
| subnets | id | name, network, purpose, is_active. После деактивации допускается повтор сети |
| ip_assignments | id или address | subnet_id → subnets, interface_id → interfaces, assigned_at, assigned_by → app_users, comment |
| service_requests | id или submission_key | device_id → devices, request_type, title, description, priority, status, created_by и assigned_to → app_users, created_at, due_at, closed_at, resolution, cancellation_reason, row_version |
| work_logs | id | request_id → service_requests, performed_by → app_users, performed_at, duration_minutes, description, result |
| maintenance_tasks | id | device_id → devices, work_type, description, planned_at, responsible_user_id и created_by → app_users, created_at, cancelled_at, cancellation_reason, row_version |
| maintenance_requests | task_id или request_id | task_id → maintenance_tasks, request_id → service_requests |
| audit.operations | operation_id | actor_id → app_users |
| audit.events | id | operation_id → operations, entity_type, entity_id, action, occurred_at, comment |
| audit.changes | (event_id, field_name) | event_id → events, old_value, new_value |

Здание, помещение и шкаф образуют три уровня иерархии. Вид места определяется глубиной дерева. У зданий `parent_id` равен `NULL`. Индекс `location_siblings` с условием `NULLS NOT DISTINCT` обеспечивает уникальность имён и на этом уровне. [Определения таблиц и индексов](../db/migrations/001_tables.sql)

У кабельной линии пара `(link_id, side)` однозначно определяет порт, а порт — линию и сторону. При запуске плановой задачи `task_id` и `request_id` уникальны по отдельности. Повторный запуск возвращает уже созданную заявку. [Проверки при фиксации транзакции](../db/migrations/006_deferred_checks.sql)

## Нормальные формы

**1НФ.** Каждый перечисленный атрибут содержит одно значение своего домена. Концы кабеля, IP-назначения, работы и изменения отдельных полей представлены строками. Пара «тип объекта, идентификатор» в истории указывает также на удалённые объекты и формируется кодом БД.

**2НФ.** В отношениях с одноколоночными ключами частичных зависимостей нет. Среди соседей имя определяет конкретное место только вместе с родителем, модель — с производителем, порт — с устройством. Сторона кабеля идентифицирует интерфейс только вместе с кабелем. Старое и новое значения поля зависят одновременно от события и имени поля.

**3НФ.** В рамках перечисленных предметных зависимостей их детерминанты являются суперключами. Производитель и тип зависят от модели и хранятся в справочниках. Расположение и ответственный относятся к устройству. Заявка определяет устройство работы. В плане и заявке устройство хранится как самостоятельный факт, поскольку каждый существует до связывания. Таблица соответствия имеет два простых ключа. Совпадение устройств проверяет триггер. Отмена, закрытие и наличие результата задают ограничения на допустимые состояния. Время и текст результата индивидуальны для каждой записи.

Ключ родительского отношения входит в дочернее как FK, поэтому соединение со справочником или владельцем восстанавливает исходные факты без ложных комбинаций. Необязательные связи читаются через LEFT JOIN. Локальные зависимости сохраняют PK и UNIQUE. Ограничения между отношениями (два конца кабеля, единое устройство плана и заявки, допустимость сетевого адреса) дополнительно проверяет БД. Имя устройства, MAC, серийный номер и время события могут повторяться. Отчётные агрегаты, полный путь, занятость, вид места и просрочка вычисляются при чтении.
