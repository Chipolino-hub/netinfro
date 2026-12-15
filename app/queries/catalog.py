from dataclasses import dataclass


@dataclass(frozen=True)
class Screen:
    title: str
    view: str
    columns: str
    create: str = ""
    actions: str = ""
    search: str = ""


SCREENS = {
    "devices": Screen("Оборудование", "v_device_inventory", "inventory_number name model location lifecycle_status technical_condition", "register_device", "update_device move_device set_device_condition set_device_lifecycle retire_device", "inventory_number name manufacturer model serial_number location device_type"),
    "interfaces": Screen("Интерфейсы", "v_interfaces", "port_name kind connector_type speed_mbps is_free is_archived", "add_interface", "update_interface archive_interface", "port_name"),
    "connections": Screen("Соединения", "v_active_connections", "endpoint_a endpoint_b medium label", "connect_ports", "disconnect_link", "endpoint_a endpoint_b label"),
    "subnets": Screen("Подсети", "v_subnets", "name network purpose is_active", "create_subnet", "update_subnet deactivate_subnet", "name"),
    "addresses": Screen("IP-адреса", "v_ip_assignments", "address subnet port_name assigned_at", "assign_ip", "release_ip", "port_name subnet"),
    "requests": Screen("Заявки", "v_request_list", "id title inventory_number status priority assignee due_at overdue", "create_request", "assign_request claim_request triage_request start_request pause_request resume_request close_request cancel_request", "title inventory_number"),
    "works": Screen("Выполненные работы", "v_work", "inventory_number performer performed_at duration_minutes description result", "add_work_log", "update_work_log", "inventory_number performer"),
    "plans": Screen("План обслуживания", "v_maintenance_schedule", "work_type inventory_number planned_at responsible status overdue", "create_maintenance_task", "update_maintenance_task start_maintenance_task cancel_maintenance_task", "work_type inventory_number"),
    "users": Screen("Пользователи", "v_users", "username full_name role_code is_active", "create_user", "update_user change_password", "username full_name"),
    "locations": Screen("Места размещения", "v_locations", "path kind is_active", "create_location", "update_location", "path"),
    "manufacturers": Screen("Производители", "v_manufacturers", "name is_active", "create_manufacturer", "update_manufacturer", "name"),
    "types": Screen("Типы устройств", "v_device_types", "name is_active", "create_device_type", "update_device_type", "name"),
    "models": Screen("Модели", "v_models", "name manufacturer device_type description is_active", "create_model", "update_model", "name manufacturer"),
}

NETWORK = ("interfaces", "connections", "subnets", "addresses")
ADMIN = ("users", "locations", "manufacturers", "types", "models")
ADMIN_SCREENS = frozenset(ADMIN)


def search_filter(section, search):
    text = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    terms = [f"{column}::text ILIKE %s" for column in SCREENS[section].search.split()]
    params = [f"%{text}%"] * len(terms)
    if section == "addresses":
        terms.extend(["host(address) LIKE %s", "network::text ILIKE %s"])
        params.extend([f"{text}%", f"%{text}%"])
    if section == "requests":
        terms.append("id::text=%s")
        params.append(search.removeprefix("№").strip())
    return "(" + " OR ".join(terms) + ")", params


LABELS = dict(line.split("=", 1) for line in """
id=№
inventory_number=Инвентарный номер
serial_number=Серийный номер
name=Наименование
model=Модель
model_id=Модель
manufacturer=Производитель
manufacturer_id=Производитель
device_type=Тип устройства
device_type_id=Тип устройства
location=Размещение
location_id=Место размещения
responsible=Ответственный
responsible_user_id=Ответственный
lifecycle_status=Эксплуатация
technical_condition=Состояние
purchase_date=Дата покупки
commissioned_date=Дата ввода
device_id=Устройство
port_name=Интерфейс
kind=Вид
connector_type=Разъём
mac_address=MAC-адрес
speed_mbps=Скорость, Мбит/с
is_archived=В архиве
is_free=Свободный порт
endpoint_a=Первый порт
endpoint_b=Второй порт
port_a=Первый порт
port_b=Второй порт
medium=Среда передачи
label=Маркировка
comment=Комментарий
network=Сеть IPv4
purpose=Назначение
is_active=Активен
address=IP-адрес
subnet=Подсеть
subnet_id=Подсеть
interface_id=Интерфейс
assigned_at=Дата назначения
title=Тема
description=Описание
request_type=Вид заявки
priority=Приоритет
status=Статус
assigned_to=Исполнитель
assignee=Исполнитель
due_at=Срок исполнения
overdue=Просрочено
reason=Причина
resolution=Результат закрытия
request_id=Заявка
duration_minutes=Минуты работы
minutes=Минуты работы
performer=Исполнитель
performed_at=Дата работы
performed_by=Исполнитель
result=Результат
work_type=Вид обслуживания
planned_at=Запланировано
username=Логин
full_name=ФИО
role_code=Роль
password=Пароль
parent_id=Родительское место
path=Путь
created_at=Создано
updated_at=Обновлено
closed_at=Закрыто
cancellation_reason=Причина отмены
closing_time=Время до закрытия
count=Количество
open_count=Открыто
cancelled_count=Отменено
request_count=Всего заявок
actor=Автор
occurred_at=Время
changes=Изменения
action=Действие
entity_type=Объект
created_by=Автор
assigned_by=Назначил
cancelled_at=Дата отмены
row_version=Версия
submission_key=Ключ отправки
task_id=Задача
port_1=Первый порт
port_2=Второй порт
device_a=Первое устройство
device_b=Второе устройство
""".strip().splitlines())

CODES = dict(line.split("=", 1) for line in """
admin=Администратор
engineer=Инженер
observer=Руководитель
employee=Сотрудник
stock=На складе
in_service=В эксплуатации
maintenance=Обслуживание
retired=Списано
unknown=Не определено
operational=Исправно
faulty=Неисправно
physical=Физический
logical=Логический
fault=Неисправность
change=Изменение
low=Низкий
normal=Обычный
high=Высокий
critical=Критический
new=Новая
in_progress=В работе
waiting=Ожидание
closed=Закрыта
cancelled=Отменено
planned=Запланировано
building=Здание
room=Помещение
rack=Шкаф
INSERT=Создание
UPDATE=Изменение
DELETE=Удаление
app_users=Пользователь
locations=Место
manufacturers=Производитель
device_types=Тип устройства
device_models=Модель
devices=Устройство
interfaces=Интерфейс
network_links=Соединение
subnets=Подсеть
ip_assignments=Назначение IP
service_requests=Заявка
work_logs=Запись работы
maintenance_tasks=Плановая задача
maintenance_requests=Заявка по плану
""".strip().splitlines())

# A trailing question mark marks optional fields.
ACTIONS = {
    "register_device": ("Добавить устройство", "inventory_number name model_id location_id responsible_user_id lifecycle_status technical_condition serial_number? purchase_date? commissioned_date?"),
    "update_device": ("Изменить устройство", "inventory_number name model_id responsible_user_id serial_number? purchase_date? commissioned_date?"),
    "move_device": ("Переместить", "location_id"),
    "set_device_condition": ("Изменить состояние", "technical_condition"),
    "set_device_lifecycle": ("Изменить эксплуатацию", "lifecycle_status"),
    "retire_device": ("Списать устройство", ""),
    "add_interface": ("Добавить интерфейс", "device_id name kind connector_type? mac_address? speed_mbps?"),
    "update_interface": ("Изменить интерфейс", "name kind connector_type? mac_address? speed_mbps?"),
    "archive_interface": ("Архивировать интерфейс", ""),
    "connect_ports": ("Соединить порты", "port_a port_b medium label? comment?"),
    "disconnect_link": ("Отключить кабель", ""),
    "create_subnet": ("Добавить подсеть", "name network purpose?"),
    "update_subnet": ("Изменить подсеть", "name network purpose?"),
    "deactivate_subnet": ("Отключить подсеть", ""),
    "assign_ip": ("Назначить адрес", "subnet_id interface_id address comment?"),
    "release_ip": ("Освободить адрес", ""),
    "create_request": ("Создать заявку", "device_id title request_type priority description due_at?"),
    "report_fault": ("Сообщить о неисправности", "device_id title description"),
    "triage_request": ("Приоритет и срок", "priority due_at?"),
    "assign_request": ("Назначить исполнителя", "assigned_to"),
    "claim_request": ("Взять себе", ""),
    "start_request": ("Начать работу", ""),
    "pause_request": ("Перевести в ожидание", "reason"),
    "resume_request": ("Возобновить работу", ""),
    "close_request": ("Закрыть заявку", "resolution"),
    "cancel_request": ("Отменить заявку", "reason"),
    "add_work_log": ("Записать работу", "request_id duration_minutes description result"),
    "update_work_log": ("Исправить работу", "duration_minutes description result"),
    "create_maintenance_task": ("Запланировать обслуживание", "device_id work_type description planned_at responsible_user_id"),
    "update_maintenance_task": ("Изменить план", "device_id work_type description planned_at responsible_user_id"),
    "cancel_maintenance_task": ("Отменить план", "reason"),
    "start_maintenance_task": ("Создать заявку по плану", ""),
    "change_password": ("Сменить пароль", "password"),
}
for stem, title, fields in [
    ("user","пользователя","username full_name role_code"), ("location","место","name parent_id?"),
    ("manufacturer","производителя","name"), ("device_type","тип","name"),
    ("model","модель","manufacturer_id device_type_id name description?")
]:
    ACTIONS["create_"+stem] = ("Добавить "+title, fields + (" password" if stem=="user" else ""))
    ACTIONS["update_"+stem] = ("Изменить "+title, fields+" is_active")

ENUMS = {"lifecycle_status":"in_service stock maintenance", "technical_condition":"operational unknown faulty",
         "kind":"physical logical", "request_type":"fault maintenance change", "priority":"normal low high critical",
         "role_code":"employee engineer observer admin", "is_active":"true false"}

LOOKUPS = {
    "device_id": ("v_device_choices","inventory_number || ' · ' || name","true"),
    "location_id": ("v_locations","path","is_active"), "parent_id": ("v_locations","path","depth<3 AND is_active"),
    "model_id": ("v_models","manufacturer || ' · ' || name",
                 "is_active AND manufacturer_id IN (SELECT id FROM report.v_manufacturers WHERE is_active)"
                 " AND device_type_id IN (SELECT id FROM report.v_device_types WHERE is_active)"),
    "responsible_user_id": ("v_users","full_name","is_active"), "assigned_to": ("v_users","full_name","is_active AND role_code IN ('admin','engineer')"),
    "manufacturer_id": ("v_manufacturers","name","is_active"), "device_type_id": ("v_device_types","name","is_active"),
    "port_a": ("v_interfaces","port_name","is_free"), "port_b": ("v_interfaces","port_name","is_free"),
    "interface_id": ("v_interfaces","port_name","NOT is_archived AND lifecycle_status IN ('maintenance','in_service')"),
    "subnet_id": ("v_subnets","name || ' · ' || network::text","is_active"),
    "request_id": ("v_request_list","id || ' · ' || title","status='in_progress'")
}
