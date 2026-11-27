import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from werkzeug.security import generate_password_hash

from app.services.database import call


def seed(conn):
    admin = conn.execute("SELECT nextval(pg_get_serial_sequence('core.app_users','id'))").fetchone()[0]
    conn.execute("SELECT set_config('netinfra.actor',%s,true),set_config('netinfra.operation',%s,true)", (str(admin), str(uuid4())))
    conn.execute("""INSERT INTO core.app_users(id,username,full_name,role_code,password_hash)
                    VALUES (%s,'admin','Анна Волкова','admin',%s)""",
                 (admin, generate_password_hash(os.environ["DEMO_ADMIN_PASSWORD"])))

    def create(action, **data):
        return call(conn, action, admin, data)

    users = []
    for login, name, role, key in [
        ("engineer", "Михаил Орлов", "engineer", "ENGINEER"), ("observer", "Ирина Белова", "observer", "OBSERVER"),
        ("engineer2", "Денис Котов", "engineer", "SECOND_ENGINEER"), ("observer2", "Ольга Соколова", "observer", "SECOND_OBSERVER")
    ]:
        users.append(create("create_user", username=login, full_name=name, role_code=role,
                            password_hash=generate_password_hash(os.environ[f"DEMO_{key}_PASSWORD"])))
    racks = []
    for building in ["Главный корпус", "Лабораторный корпус"]:
        root = create("create_location", name=building)
        for number in ["101", "202"]:
            room = create("create_location", name=f"Комната {number}", parent_id=root)
            racks.append(create("create_location", name="Шкаф А", parent_id=room))
    brands = [create("create_manufacturer", name=name) for name in ["Eltex", "MikroTik", "Aquarius"]]
    types = [create("create_device_type", name=name) for name in ["Коммутатор", "Маршрутизатор", "Точка доступа", "Сервер"]]
    models = [create("create_model", manufacturer_id=brands[b], device_type_id=types[t], name=name)
              for b,t,name in [(0,0,"MES2300"),(0,1,"ESR-20"),(1,2,"cAP ax"),(2,3,"T50"),(1,0,"CRS326"),(1,1,"RB5009")]]
    nets = [create("create_subnet", name=name, network=f"10.42.{i}.0/24") for i,name in enumerate(["Управление","Лаборатория","Серверы"])]
    devices, ports = [], []
    for i in range(20):
        dev = create("register_device", inventory_number=f"NET-{i+1:03}", name=f"Узел {i+1:02}", model_id=models[i%6],
                     location_id=racks[i%4], responsible_user_id=users[0], lifecycle_status="in_service", technical_condition="operational")
        devices.append(dev)
        a,b = [create("add_interface", device_id=dev, name=f"eth{port}", kind="physical", speed_mbps=1000) for port in range(2)]
        ports.append(b)
        create("assign_ip", interface_id=a, subnet_id=nets[i%3], address=f"10.42.{i%3}.{i+10}")
    for i in range(0, 10, 2):
        create("connect_ports", port_a=ports[i], port_b=ports[i+1], medium="Витая пара", label=f"К-{i+1:02}")
    now = datetime.now(timezone.utc)
    for i, title in enumerate(["Проверить линию связи","Заменить блок питания","Диагностика порта","Проверка резервного канала","Перенос точки доступа"]):
        req = create("create_request", device_id=devices[i], request_type="fault", priority="high" if i<2 else "normal",
                     title=title, description="Зарегистрировано при осмотре оборудования.", due_at=(now-timedelta(days=i)).isoformat(), submission_key=str(uuid4()))
        if i:
            call(conn,"assign_request",admin,{"expected_version":1,"assigned_to":users[0]},req)
            call(conn,"start_request",users[0],{"expected_version":2},req)
        if i==2:
            call(conn,"pause_request",users[0],{"expected_version":3,"reason":"Ожидаем поставку модуля."},req)
        if i==3:
            call(conn,"add_work_log",users[0],{"expected_version":3,"request_id":req,"duration_minutes":45,"description":"Проверена линия.","result":"Связь восстановлена."})
            call(conn,"close_request",users[0],{"expected_version":4,"resolution":"Резервный канал исправен."},req)
        if i==4:
            call(conn,"cancel_request",admin,{"expected_version":3,"reason":"Перенос отменён."},req)
    for i in range(4):
        create("create_maintenance_task", device_id=devices[i], work_type="Плановый осмотр", description="Проверить питание, соединения и маркировку.",
               planned_at=(now+timedelta(days=i-1)).isoformat(), responsible_user_id=users[0])
