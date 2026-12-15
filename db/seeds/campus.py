"""Учебный кампус. Номера в описаниях линий и адресов соответствуют NET-xxx."""

from datetime import timedelta

from app.services.database import call


def copper(prefix, count, start=1):
    return [(f"{prefix}{i}", "RJ-45", 1000) for i in range(start, start + count)]


def fiber(prefix, count, speed=1000):
    return [(f"{prefix}{i}", "SFP+" if speed == 10000 else "SFP", speed) for i in range(1, count + 1)]


MODELS = {
    "MES2324": ("Eltex", "Коммутатор", "Ядро сети и оптические линии между корпусами.",
                copper("Gi1/0/", 24) + fiber("Te1/0/", 4, 10000)),
    "RB5009UG+S+IN": ("MikroTik", "Маршрутизатор", "Маршрутизация между подсетями и выход в интернет.",
                      [("ether1", "RJ-45", 2500)] + copper("ether", 7, 2) + fiber("sfp-sfpplus", 1, 10000)),
    "PowerEdge R450": ("Dell", "Сервер", "Стоечный сервер с отдельным портом управления.",
                       copper("eno", 2) + [("iDRAC", "RJ-45", 1000)]),
    "DS923+": ("Synology", "Сетевое хранилище", "Дисковое хранилище для резервных копий.",
               copper("LAN", 2)),
    "SG2428P": ("TP-Link", "Коммутатор", "Питание телефонов и точек доступа по кабелю Ethernet.",
                copper("Gi1/0/", 24) + fiber("SFP", 4)),
    "CRS112-8P-4S-IN": ("MikroTik", "Коммутатор", "Коммутатор доступа с питанием PoE и оптическими портами.",
                        copper("ether", 8) + fiber("sfp", 4)),
    "cAP ax": ("MikroTik", "Точка доступа", "Потолочная точка доступа Wi-Fi 6 с питанием по Ethernet.",
               copper("ether", 2)),
    "EAP245": ("TP-Link", "Точка доступа", "Двухдиапазонная точка доступа для аудиторий и холлов.",
               copper("LAN", 2)),
    "SIP-T43U": ("Yealink", "IP-телефон", "Настольный телефон с портом для подключения компьютера.",
                 [("Internet", "RJ-45", 1000), ("PC", "RJ-45", 1000)]),
}

# Путь до места монтажа. Для настольной техники и точек доступа шкаф не нужен.
PLACES = {
    "core": ("Главный корпус", "Серверная 104", "Стойка С-01"),
    "data": ("Главный корпус", "Серверная 104", "Стойка С-02"),
    "floor1": ("Главный корпус", "Кроссовая 108", "Шкаф ТК-1"),
    "floor2": ("Главный корпус", "Кроссовая 205", "Шкаф ТК-2"),
    "office": ("Главный корпус", "Кабинет 202"),
    "reception": ("Главный корпус", "Приёмная 101"),
    "hall": ("Главный корпус", "Холл 1-го этажа"),
    "meeting": ("Главный корпус", "Переговорная 212"),
    "library": ("Главный корпус", "Читальный зал 210"),
    "lab_core": ("Учебный корпус", "Серверная 112", "Стойка У-01"),
    "lab": ("Учебный корпус", "Лаборатория 116"),
    "lecture": ("Учебный корпус", "Аудитория 214"),
    "staff": ("Учебный корпус", "Преподавательская 115"),
    "bench": ("Главный корпус", "Мастерская ИТ"),
    "stock": ("Главный корпус", "Склад ИТ", "Стеллаж Р-3"),
    "archive": ("Главный корпус", "Склад ИТ", "Секция списания"),
}

# Инв. номер, наименование, модель, место, серийный номер, срок владения в днях.
DEVICES = [
    (1, "Коммутатор ядра", "MES2324", "core", "EL24A73182", 862),
    (2, "Основной шлюз", "RB5009UG+S+IN", "core", "HG409BK2T61", 749),
    (3, "Резервный шлюз", "RB5009UG+S+IN", "core", "HG409CK3S75", 488),
    (4, "Файловый сервер", "PowerEdge R450", "data", "9X4FK72", 992),
    (5, "Хранилище копий", "DS923+", "data", "23A0M5R73104", 720),
    (6, "Коммутатор доступа", "SG2428P", "floor1", "224B60810439", 621),
    (7, "Коммутатор PoE", "CRS112-8P-4S-IN", "floor2", "CD10P72MT18", 650),
    (8, "Точка доступа", "cAP ax", "office", "HGR08BX6P27", 381),
    (9, "Телефон секретаря", "SIP-T43U", "reception", "T43U23516008", 478),
    (10, "Гостевая точка", "EAP245", "hall", "223C50761304", 583),
    (11, "Телефон для ВКС", "SIP-T43U", "meeting", "T43U23516015", 478),
    (12, "Точка доступа", "EAP245", "library", "223C50761319", 583),
    (13, "Коммутатор корпуса", "MES2324", "lab_core", "EL24B91024", 822),
    (14, "Коммутатор доступа", "SG2428P", "lab_core", "224B60810454", 621),
    (15, "Сервер практикумов", "PowerEdge R450", "lab_core", "5N8ML46", 647),
    (16, "Точка доступа", "cAP ax", "lab", "HGR08BX6P31", 381),
    (17, "Точка доступа", "EAP245", "lecture", "226D30682871", 229),
    (18, "Телефон кафедры", "SIP-T43U", "staff", "T43U24710258", 345),
    (19, "Хранилище проектов", "DS923+", "lab_core", "24B0M5R17829", 328),
    (20, "Точка доступа", "cAP ax", "meeting", "HGW09BY8K63", 162),
    (21, "Коммутатор PoE", "CRS112-8P-4S-IN", "bench", "CD10P72MT29", 796),
    (22, "Запасная точка", "cAP ax", "stock", "HGW09BY8K64", 52),
    (23, "Резервный телефон", "SIP-T43U", "stock", "T43U24710269", 33),
    (24, "Точка доступа", "EAP245", "archive", "219B50741526", 1630),
]

# Код линии, устройство и порт с каждой стороны, среда, назначение.
LINKS = [
    ("МГ-01", 1, "Te1/0/1", 2, "sfp-sfpplus1", "DAC 10 Гбит/с", "Основной шлюз в стойке С-01"),
    ("МГ-02", 1, "Te1/0/2", 3, "sfp-sfpplus1", "DAC 10 Гбит/с", "Резервный маршрут в интернет"),
    ("ВОЛС-01", 1, "Te1/0/3", 13, "Te1/0/1", "Оптика OS2", "Межкорпусная магистраль, волокна 1 и 2"),
    ("СКС-104-01", 1, "Gi1/0/1", 4, "eno1", "Витая пара Cat.6", "Общие папки подразделений"),
    ("СКС-104-02", 1, "Gi1/0/2", 5, "LAN1", "Витая пара Cat.6", "Резервное копирование файлов"),
    ("СКС-104-03", 1, "Gi1/0/3", 4, "iDRAC", "Витая пара Cat.6", "Управление файловым сервером"),
    ("СКС-108-24", 1, "Gi1/0/21", 6, "Gi1/0/24", "Витая пара Cat.6", "Первый этаж главного корпуса"),
    ("СКС-205-08", 1, "Gi1/0/22", 7, "ether8", "Витая пара Cat.6", "Второй этаж главного корпуса"),
    ("Р-202-01", 7, "ether1", 8, "ether1", "Витая пара Cat.6", "Розетка над дверью кабинета 202, PoE"),
    ("Р-101-04", 6, "Gi1/0/4", 9, "Internet", "Витая пара Cat.5e", "Рабочее место секретаря"),
    ("Р-100-02", 6, "Gi1/0/5", 10, "LAN1", "Витая пара Cat.6", "Гостевой Wi-Fi у стойки информации"),
    ("Р-212-03", 7, "ether2", 11, "Internet", "Витая пара Cat.6", "Телефон на столе переговоров"),
    ("Р-210-01", 7, "ether3", 12, "LAN1", "Витая пара Cat.6", "Зона электронного каталога"),
    ("СКС-112-24", 13, "Gi1/0/24", 14, "Gi1/0/24", "Витая пара Cat.6", "Распределение питания PoE"),
    ("СКС-112-01", 13, "Gi1/0/1", 15, "eno1", "Витая пара Cat.6", "Учебные виртуальные машины"),
    ("СКС-112-02", 13, "Gi1/0/2", 15, "iDRAC", "Витая пара Cat.6", "Управление учебным сервером"),
    ("У-116-03", 14, "Gi1/0/3", 16, "ether1", "Витая пара Cat.6", "Стенды сетевой лаборатории"),
    ("У-214-01", 14, "Gi1/0/6", 17, "LAN1", "Витая пара Cat.6", "Зона у кафедры лектора"),
    ("У-115-05", 14, "Gi1/0/8", 18, "Internet", "Витая пара Cat.5e", "Внутренний номер кафедры 315"),
    ("СКС-112-04", 13, "Gi1/0/4", 19, "LAN1", "Витая пара Cat.6", "Проекты учебных групп"),
    ("Р-212-06", 7, "ether4", 20, "ether1", "Витая пара Cat.6", "Беспроводная сеть переговорной"),
]

# Номер VLAN, третий октет, название, назначение, устройства и адреса хостов.
SUBNETS = [
    (10, 0, "Управление", "Управление сетью и серверами", [
        (1, "Vlan10", 10), (2, "vlan10", 1), (3, "vlan10", 2), (6, "Vlan10", 11),
        (7, "vlan10", 12), (13, "Vlan10", 20), (14, "Vlan10", 21),
        (4, "iDRAC", 31), (15, "iDRAC", 32)]),
    (20, 20, "Серверы", "Файловые ресурсы и резервное копирование", [
        (2, "vlan20", 1), (4, "eno1", 10), (5, "LAN1", 12)]),
    (30, 30, "Точки доступа", "Управление беспроводными точками обоих корпусов", [
        (2, "vlan30", 1), (8, "ether1", 11), (10, "LAN1", 12), (12, "LAN1", 13),
        (16, "ether1", 21), (17, "LAN1", 22), (20, "ether1", 14)]),
    (40, 40, "Телефония", "Внутренние номера подразделений", [
        (2, "vlan40", 1), (9, "Internet", 11), (11, "Internet", 12), (18, "Internet", 15)]),
    (50, 50, "Практикумы", "Стенды и проекты учебного корпуса", [
        (2, "vlan50", 1), (15, "eno1", 10), (19, "LAN1", 15)]),
]


def populate_network(conn, users, today):
    def create(action, **data):
        return call(conn, action, users["admin"], data)

    locations = {}
    for path in PLACES.values():
        for depth in range(1, len(path) + 1):
            key = path[:depth]
            if key not in locations:
                locations[key] = create("create_location", name=key[-1], parent_id=locations.get(key[:-1]))

    brands, types, models = {}, {}, {}
    for model, (brand, kind, description, _) in MODELS.items():
        if brand not in brands:
            brands[brand] = create("create_manufacturer", name=brand)
        if kind not in types:
            types[kind] = create("create_device_type", name=kind)
        models[model] = create("create_model", manufacturer_id=brands[brand], device_type_id=types[kind],
                               name=model, description=description)

    devices, ports = {}, {}
    for number, name, model, place, serial, age in DEVICES:
        status, condition = {
            "stock": ("stock", "unknown"), "bench": ("maintenance", "faulty"),
            "archive": ("maintenance", "faulty"),
        }.get(place, ("in_service", "operational"))
        owner = "engineer2" if place in {"lab_core", "lab", "lecture", "staff", "bench"} else "engineer"
        purchase = today - timedelta(days=age)
        commissioned = None if status == "stock" else (purchase + timedelta(days=7 + age % 11)).isoformat()
        device = create("register_device", inventory_number=f"NET-{number:03}", name=name, model_id=models[model],
                        location_id=locations[PLACES[place]], serial_number=serial, responsible_user_id=users[owner],
                        lifecycle_status=status, technical_condition=condition,
                        purchase_date=purchase.isoformat(), commissioned_date=commissioned)
        devices[number] = device
        for index, (port, connector, speed) in enumerate(MODELS[model][3], 1):
            ports[number, port] = create("add_interface", device_id=device, name=port, kind="physical",
                                         connector_type=connector, speed_mbps=speed,
                                         mac_address=f"02:42:ac:11:{number:02x}:{index:02x}")
        if place == "archive":
            call(conn, "retire_device", users["admin"],
                 {"expected_version": 1, "reason": "Повреждение платы питания. Ремонт экономически нецелесообразен."},
                 device)

    for label, left, a, right, b, medium, comment in LINKS:
        create("connect_ports", port_a=ports[left, a], port_b=ports[right, b],
               medium=medium, label=label, comment=comment)

    names = {number: name for number, name, *_ in DEVICES}
    for vlan, octet, title, purpose, hosts in SUBNETS:
        prefix = f"10.42.{octet}"
        subnet = create("create_subnet", name=title, network=prefix + ".0/24", purpose=purpose)
        for number, port, host in hosts:
            if port.lower().startswith("vlan"):
                ports[number, port] = create("add_interface", device_id=devices[number], name=port, kind="logical")
            create("assign_ip", interface_id=ports[number, port], subnet_id=subnet,
                   address=f"{prefix}.{host}", comment=f"{names[number]}, VLAN {vlan}")
    return devices
