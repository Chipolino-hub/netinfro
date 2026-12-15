import csv
import io
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row

from app import create_app
from app.config import database_config
from app.queries.catalog import SCREENS
from app.queries.reports import REPORTS
from app.services.database import call, change, new_password_hash, rows, sign_in
from app.services.permissions import allowed_for
from desktop.data import AccessError, Inventory, export_csv

TEST_DB = "netinfra_test"


def connection(role="runtime"):
    conn = psycopg.connect(**database_config(role,TEST_DB),row_factory=dict_row)
    conn.isolation_level = psycopg.IsolationLevel.SERIALIZABLE
    if role=="runtime":
        token = sign_in("admin",os.environ["DEMO_ADMIN_PASSWORD"],database_config(role,TEST_DB))
        conn.execute("SELECT set_config('netinfra.session_token',%s,true)",(str(token),))
    if conn.execute("SELECT current_database() AS db").fetchone()["db"]!=TEST_DB:
        conn.close()
        raise RuntimeError("Проверки разрешены только в netinfra_test")
    if role=="migrator":
        conn.execute("SET LOCAL ROLE netinfra_owner")
    return conn


def one(conn, query, params=()):
    return next(iter(conn.execute(query,params).fetchone().values()))


def device_data(conn):
    row = conn.execute("SELECT model_id,location_id,responsible_user_id FROM report.v_device_inventory WHERE inventory_number='NET-001'").fetchone()
    return dict(row,inventory_number="QA-"+uuid4().hex,name="Тестовый узел",lifecycle_status="in_service",technical_condition="operational")


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.conn = connection("migrator")
        self.addCleanup(self.conn.close)
        self.admin = one(self.conn,"SELECT id FROM report.v_users WHERE username='admin'")
        self.engineer = one(self.conn,"SELECT id FROM report.v_users WHERE username='engineer'")
        self.other = one(self.conn,"SELECT id FROM report.v_users WHERE username='engineer2'")
        self.device = one(self.conn,"SELECT id FROM report.v_device_inventory WHERE inventory_number='NET-001'")
        self.run_op = lambda name,data,obj=None:call(self.conn,name,self.admin,data,obj)

    def refused(self, fn, states):
        with self.assertRaises(psycopg.Error) as caught:
            with self.conn.transaction():
                fn()
        self.assertIn(caught.exception.sqlstate,states)

    def make_request(self):
        data = dict(device_id=self.device,title="Диагностика",description="Осмотр",request_type="fault",priority="normal",submission_key=str(uuid4()))
        return self.run_op("create_request",data),data

    def test_inventory_and_foreign_key(self):
        data = device_data(self.conn)
        self.run_op("register_device",data)
        self.refused(lambda:self.run_op("register_device",data),["23505"])
        self.refused(lambda:self.run_op("add_interface",dict(device_id=-1,name="x",kind="physical")),["23503"])

    def test_location_cycle_and_depth(self):
        root = self.run_op("create_location",{"name":uuid4().hex})
        child = self.run_op("create_location",{"name":"Помещение","parent_id":root})
        rack = self.run_op("create_location",{"name":"Шкаф","parent_id":child})
        self.refused(lambda:self.run_op("update_location",dict(name="Цикл",parent_id=rack,is_active=True),root),["P0001"])
        self.refused(lambda:self.run_op("create_location",dict(name="Лишний уровень",parent_id=rack)),["P0001"])

    def test_device_choice_tracks_room_and_retirement(self):
        data = device_data(self.conn)
        device = self.run_op("register_device", data)
        building = self.run_op("create_location", {"name": uuid4().hex})
        room = self.run_op("create_location", {"name": "Аудитория 214", "parent_id": building})
        rack = self.run_op("create_location", {"name": "Шкаф ТК-9", "parent_id": room})
        self.run_op("move_device", dict(location_id=rack, expected_version=1), device)
        item = self.conn.execute("SELECT name FROM report.v_device_choices WHERE id=%s", (device,)).fetchone()
        model = one(self.conn, "SELECT name FROM report.v_models WHERE id=%s", (data["model_id"],))
        self.assertIn(model, item["name"])
        self.assertTrue(item["name"].endswith(" — Аудитория 214"))
        self.assertNotIn("ТК-9", item["name"])
        self.run_op("retire_device", {"expected_version": 2}, device)
        self.assertFalse(one(self.conn, "SELECT EXISTS(SELECT FROM report.v_device_choices WHERE id=%s)", (device,)))

    def test_link_cardinality_at_commit(self):
        # Independent transaction closes at COMMIT with an unfinished cable.
        with self.assertRaises(psycopg.errors.RaiseException):
            with closing(connection("migrator")) as conn, conn:
                link = one(conn,"INSERT INTO core.network_links(medium,created_by) VALUES ('Медь',%s) RETURNING id",(self.admin,))
                port = one(conn,"SELECT id FROM report.v_interfaces WHERE is_free LIMIT 1")
                conn.execute("INSERT INTO core.link_ports VALUES (%s,%s,1)",(port,link))
        self.assertFalse(one(self.conn,"SELECT EXISTS(SELECT FROM core.network_links WHERE id=%s)",(link,)))

    def test_occupied_and_logical_ports(self):
        busy = one(self.conn,"SELECT port_a FROM report.v_active_connections LIMIT 1")
        free = one(self.conn,"SELECT id FROM report.v_interfaces WHERE is_free AND device_id<>%s LIMIT 1",(self.device,))
        logical = self.run_op("add_interface",dict(device_id=self.device,name=uuid4().hex,kind="logical"))
        self.refused(lambda:self.run_op("connect_ports",dict(port_a=busy,port_b=free,medium="Медь")),["23505"])
        def invalid_link():
            self.run_op("connect_ports",dict(port_a=logical,port_b=free,medium="Медь"))
            self.conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
        self.refused(invalid_link,["P0001"])
        self.refused(lambda:self.run_op("archive_interface",{},busy),["P0001"])

    def test_ip_and_subnet(self):
        ip = self.conn.execute("SELECT address::text,subnet_id,interface_id,network::text FROM report.v_ip_assignments LIMIT 1").fetchone()
        self.refused(lambda:self.run_op("assign_ip",ip),["23505"])
        for addr in ("192.0.2.1","10.42.0.0","10.42.0.255","2001:db8::1"):
            self.refused(lambda:self.run_op("assign_ip",dict(ip,address=addr)),["P0001","23514"])
        self.refused(lambda:self.run_op("create_subnet",dict(name="Повтор",network=ip["network"])),["23P01"])
        self.refused(lambda:self.run_op("update_subnet",dict(name="Изменение",network="192.0.2.0/24"),ip["subnet_id"]),["P0001"])
        self.refused(lambda:self.run_op("deactivate_subnet",{},ip["subnet_id"]),["P0001"])

    def test_request_and_work_rules(self):
        req,_ = self.make_request()
        self.refused(lambda:self.run_op("close_request",dict(expected_version=1,resolution="Готово"),req),["P0001"])
        call(self.conn,"claim_request",self.engineer,{"expected_version":1},req)
        call(self.conn,"start_request",self.engineer,{"expected_version":2},req)
        self.refused(lambda:self.run_op("close_request",dict(expected_version=3,resolution="Готово"),req),["P0001"])
        work = dict(request_id=req,expected_version=3,description="Тест",result="Исправно",duration_minutes=5)
        self.refused(lambda:call(self.conn,"add_work_log",self.other,work),["42501","P0001"])
        wid = call(self.conn,"add_work_log",self.engineer,work)
        call(self.conn,"update_work_log",self.engineer,dict(work,expected_version=4,duration_minutes=8),wid)
        self.assertEqual(one(self.conn,"SELECT minutes FROM report.v_request_list WHERE id=%s",(req,)),8)
        self.refused(lambda:self.run_op("close_request",dict(expected_version=5,resolution=" "),req),["23514"])
        self.run_op("close_request",dict(expected_version=5,resolution="Выполнено"),req)
        self.refused(lambda:self.run_op("update_work_log",dict(work,expected_version=6),wid),["P0001"])

    def test_plan_match_and_repeat(self):
        task = self.run_op("create_maintenance_task",dict(device_id=self.device,work_type="ТО",description="Осмотр",planned_at="2026-01-02",responsible_user_id=self.engineer))
        req,_ = self.make_request()
        self.refused(lambda:self.conn.execute("INSERT INTO core.maintenance_requests VALUES (%s,%s)",(task,req)),["P0001"])
        linked = self.run_op("start_maintenance_task",{"expected_version":1},task)
        self.assertEqual(linked,self.run_op("start_maintenance_task",{"expected_version":1},task))
        self.refused(lambda:self.run_op("cancel_maintenance_task",{"expected_version":1,"reason":"Изменение"},task),["P0001"])

    def test_waiting_requires_a_reason_and_preserves_version_on_failure(self):
        req,_ = self.make_request()
        call(self.conn,"claim_request",self.engineer,{"expected_version":1},req)
        call(self.conn,"start_request",self.engineer,{"expected_version":2},req)
        for reason in (None," ","\t\r\n"):
            self.refused(lambda:self.run_op("pause_request",dict(expected_version=3,reason=reason),req),["P0001"])
        self.run_op("pause_request",dict(expected_version=3,reason="Ожидаем запасной порт"),req)
        self.assertEqual(one(self.conn,"SELECT status FROM report.v_request_list WHERE id=%s",(req,)),"waiting")
        self.assertEqual(one(self.conn,"SELECT comment FROM report.v_request_history WHERE request_id=%s ORDER BY id DESC LIMIT 1",(req,)),"Ожидаем запасной порт")

    def test_plan_history_follows_device_at_time_of_event(self):
        target = self.run_op("register_device",device_data(self.conn))
        plan = dict(device_id=self.device,work_type="ТО",description="Осмотр",planned_at="2030-01-02",responsible_user_id=self.engineer)
        task = self.run_op("create_maintenance_task",plan)
        plan.update(device_id=target,expected_version=1)
        self.run_op("update_maintenance_task",plan,task)
        self.run_op("update_maintenance_task",dict(plan,description="Контрольный осмотр",expected_version=2),task)
        self.run_op("start_maintenance_task",{"expected_version":3},task)
        def events(device):
            return self.conn.execute("""SELECT id,entity_type,action,changes FROM report.v_device_history
                WHERE entity_type IN ('maintenance_tasks','maintenance_requests') AND entity_id=%s AND device_id=%s
                ORDER BY id""",(task,device)).fetchall()
        old,new = events(self.device),events(target)
        self.assertEqual([r["action"] for r in old],["INSERT","UPDATE"])
        self.assertEqual(old[-1]["id"],new[0]["id"])
        self.assertEqual(len(new),4)
        self.assertEqual(new[0]["changes"]["device_id"],[str(self.device),str(target)])
        self.assertIn("description",new[1]["changes"])
        self.assertIn("row_version",new[2]["changes"])
        self.assertEqual((new[3]["entity_type"],new[3]["action"]),("maintenance_requests","INSERT"))

    def test_retirement_and_row_version(self):
        self.refused(lambda:self.run_op("retire_device",{"expected_version":1},self.device),["P0001"])
        self.run_op("set_device_condition",dict(expected_version=1,technical_condition="unknown"),self.device)
        self.refused(lambda:self.run_op("set_device_condition",dict(expected_version=1,technical_condition="operational"),self.device),["P0001"])

    def test_idempotent_request(self):
        req,data = self.make_request()
        self.assertEqual(self.run_op("create_request",data),req)
        self.refused(lambda:self.run_op("create_request",dict(data,title="Другая тема")),["P0001"])
        self.refused(lambda:call(self.conn,"create_request",self.engineer,data),["P0001"])

    def test_submission_replay_after_triage_and_retirement(self):
        dev = self.run_op("register_device",device_data(self.conn))
        data = dict(device_id=dev,title="Питание",description="Нет индикации",request_type="fault",
                    priority="normal",due_at="2026-12-10T18:00:00+05:00",submission_key=str(uuid4()))
        req = self.run_op("create_request",data)
        self.run_op("triage_request",dict(expected_version=1,priority="high"),req)
        self.run_op("cancel_request",dict(expected_version=2,reason="Проверено"),req)
        self.run_op("retire_device",dict(expected_version=1),dev)
        self.assertEqual(self.run_op("create_request",dict(data,due_at="2026-12-10T13:00:00Z")),req)
        self.refused(lambda:self.run_op("create_request",dict(data,priority="high",due_at=None)),["P0001"])
        self.assertEqual(one(self.conn,"SELECT count(*) FROM core.service_requests WHERE device_id=%s",(dev,)),1)

    def test_required_text_and_priority(self):
        _,data = self.make_request()
        data["submission_key"] = str(uuid4())
        self.refused(lambda:self.run_op("create_request",dict(data,priority=None)),["P0001"])
        self.refused(lambda:self.run_op("create_request",dict(data,description=" \t\n ")),["23514"])

    def test_historical_plan_owner_can_be_deactivated_after_handover(self):
        uid = self.run_op("create_user",dict(username=uuid4().hex,full_name="Исполнитель",role_code="engineer",
                                            password_hash=new_password_hash(uuid4().hex)))
        user = self.conn.execute("SELECT * FROM report.v_users WHERE id=%s",(uid,)).fetchone()
        disable = lambda:self.run_op("update_user",dict(user,is_active=False),uid)
        task = self.run_op("create_maintenance_task",dict(device_id=self.device,work_type="ТО",
                           description="Осмотр",planned_at="2030-01-02",responsible_user_id=uid))
        self.refused(disable,["P0001"])
        req = self.run_op("start_maintenance_task",{"expected_version":1},task)
        self.refused(disable,["P0001"])
        self.run_op("assign_request",dict(expected_version=1,assigned_to=self.engineer),req)
        disable()
        self.assertEqual(one(self.conn,"SELECT responsible_user_id FROM core.maintenance_tasks WHERE id=%s",(task,)),uid)

    def test_work_edit_permissions_follow_reassignment_and_closure(self):
        req,_ = self.make_request()
        call(self.conn,"claim_request",self.engineer,{"expected_version":1},req)
        call(self.conn,"start_request",self.engineer,{"expected_version":2},req)
        wid = call(self.conn,"add_work_log",self.engineer,dict(request_id=req,expected_version=3,duration_minutes=8,
                        description="Проверена линия",result="Исправно"))
        self.run_op("assign_request",dict(expected_version=4,assigned_to=self.other),req)
        work = self.conn.execute("SELECT * FROM report.v_work WHERE id=%s",(wid,)).fetchone()
        for uid in (self.engineer,self.other):
            self.assertFalse(allowed_for(dict(id=uid,role_code="engineer"),"update_work_log",work))
            edit = dict(expected_version=5,duration_minutes=10,description="Уточнение",result="Готово")
            self.refused(lambda:call(self.conn,"update_work_log",uid,edit,wid),["42501","P0001"])
        self.run_op("close_request",dict(expected_version=5,resolution="Завершено"),req)
        closed = self.conn.execute("SELECT * FROM report.v_work WHERE id=%s",(wid,)).fetchone()
        self.assertFalse(allowed_for(dict(id=self.admin,role_code="admin"),"update_work_log",closed))

    def test_partial_operation_rolls_back_with_history(self):
        events = one(self.conn,"SELECT count(*) FROM audit.events")
        links = one(self.conn,"SELECT count(*) FROM core.network_links")
        port = one(self.conn,"SELECT id FROM report.v_interfaces WHERE is_free LIMIT 1")
        def fail():
            self.run_op("connect_ports",dict(port_a=port,port_b=port,medium="Медь"))
        self.refused(fail,["23505"])
        self.assertEqual(one(self.conn,"SELECT count(*) FROM core.network_links"),links)
        def audit_failure():
            self.run_op("register_device",device_data(self.conn))
            self.conn.execute("SELECT 1/0")
        self.refused(audit_failure,["22012"])
        self.assertEqual(one(self.conn,"SELECT count(*) FROM audit.events"),events)

    def test_runtime_rights_and_history(self):
        with connection() as conn:
            for query in ["INSERT INTO core.devices DEFAULT VALUES","SELECT password_hash FROM core.app_users","DELETE FROM audit.events"]:
                with self.assertRaises(psycopg.errors.InsufficientPrivilege), conn.transaction():
                    conn.execute(query)
            self.assertFalse(one(conn,"SELECT EXISTS(SELECT FROM report.v_history WHERE changes ? 'password_hash')"))
        self.refused(lambda:self.conn.execute("DELETE FROM audit.changes WHERE false"),["P0001"])

    def test_isolation_and_actor(self):
        self.refused(lambda:call(self.conn,"create_subnet",one(self.conn,"SELECT id FROM report.v_users WHERE username='observer'"),{}),["42501"])
        with psycopg.connect(**database_config("runtime",TEST_DB)) as conn:
            with self.assertRaisesRegex(psycopg.errors.RaiseException,"SERIALIZABLE"), conn.transaction():
                call(conn,"create_subnet",self.admin,{})


class RaceTests(unittest.TestCase):
    def test_simultaneous_submission_returns_one_ticket(self):
        config = database_config("runtime",TEST_DB)
        token = sign_in("engineer",os.environ["DEMO_ENGINEER_PASSWORD"],config)
        try:
            actor = rows("SELECT id FROM api.session_user_info()",config=config,token=token)[0]["id"]
            device = rows("SELECT id FROM report.v_device_inventory WHERE inventory_number='NET-001'",config=config,token=token)[0]["id"]
            data = dict(device_id=device,title="Проверка соединения",description="Нет связи",request_type="fault",
                        priority="normal",submission_key=str(uuid4()))
            barrier = Barrier(2,timeout=10)
            def submit():
                barrier.wait()
                return change("create_request",actor,data,config=config,token=token)
            with ThreadPoolExecutor(2) as pool:
                futures = [pool.submit(submit) for _ in range(2)]
                ids = [f.result() for f in futures]
            self.assertEqual(ids[0],ids[1])
            self.assertEqual(rows("SELECT id FROM report.v_request_list WHERE submission_key=%s",
                                  (data["submission_key"],),config=config,token=token),[{"id":ids[0]}])
        finally:
            rows("SELECT api.sign_out()",config=config,token=token)

    def race(self, first, second):
        barrier = Barrier(2,timeout=8)
        def worker(operation):
            try:
                with closing(connection()) as conn, conn:
                    # connection() performs a query, establishing the snapshot before the barrier.
                    barrier.wait()
                    operation(conn)
                return "ok"
            except psycopg.Error as exc:
                return exc.sqlstate
        with ThreadPoolExecutor(2) as pool:
            return list(pool.map(worker,[first,second]))

    def test_duplicate_address(self):
        with connection() as conn:
            actor = one(conn,"SELECT id FROM report.v_users WHERE username='admin'")
            iface = one(conn,"SELECT id FROM report.v_interfaces WHERE is_free LIMIT 1")
            rid = uuid4().int % (2**22)
            base = f"100.{64+(rid>>16)%64}.{(rid>>8)%256}.{rid%64*4}"
            net = call(conn,"create_subnet",actor,dict(name=uuid4().hex,network=base+"/30"))
            addr = base.rsplit(".",1)[0]+"."+str(int(base.rsplit(".",1)[1])+1)
        def assign(conn):
            call(conn,"assign_ip",actor,dict(address=addr,subnet_id=net,interface_id=iface))
        results = self.race(assign,assign)
        self.assertEqual(results.count("ok"),1,results)
        self.assertTrue(set(results)<={"ok","23505","40001"},results)
        with connection() as conn:
            self.assertEqual(one(conn,"SELECT count(*) FROM report.v_ip_assignments WHERE address=%s::inet",(addr,)),1)

    def test_retirement_vs_request(self):
        with connection() as conn:
            actor = one(conn,"SELECT id FROM report.v_users WHERE username='admin'")
            dev = call(conn,"register_device",actor,device_data(conn))
        def retire(conn):
            call(conn,"retire_device",actor,{"expected_version":1},dev)
        def register(conn):
            call(conn,"create_request",actor,dict(device_id=dev,submission_key=str(uuid4()),request_type="fault",title="Тест",description="Проверка",priority="normal"))
        results = self.race(retire,register)
        self.assertEqual(results.count("ok"),1,results)
        with connection() as conn:
            self.assertFalse(one(conn,"""SELECT EXISTS(SELECT FROM report.v_device_inventory d JOIN report.v_request_list r ON r.device_id=d.id
                             WHERE d.id=%s AND d.lifecycle_status='retired' AND r.is_open)""",(dev,)))


class EmployeeAccessTests(unittest.TestCase):
    def setUp(self):
        self.config = database_config("runtime",TEST_DB)
        self.admin = Inventory(TEST_DB)
        self.assertTrue(self.admin.login("admin",os.environ["DEMO_ADMIN_PASSWORD"]))
        self.addCleanup(self.admin.logout)
        self.device = self.admin.listing("devices","NET-001",0,"")[0]["id"]

    def employee(self):
        user = Inventory(TEST_DB)
        name, password = uuid4().hex,uuid4().hex
        self.admin.save("create_user",None,dict(username=name,full_name="Тест доступа",role_code="employee",password=password),None)
        self.assertTrue(user.login(name,password))
        self.addCleanup(user.logout)
        return user

    def test_self_registration_input_and_hash(self):
        user = Inventory(TEST_DB)
        name, password = "reg-"+uuid4().hex[:18], uuid4().hex
        person = "Анна Мария О’Коннор"
        for login,full,secret,repeat in (("x",person,password,password),(name,"123",password,password),
                                         (name,person,"short","short"),(name,person,password,"другой")):
            with self.subTest(login=login,full=full), self.assertRaises(ValueError):
                user.register(login,full,secret,repeat)
        uid = user.register(" "+name+" ",person,password,password)
        with self.assertRaisesRegex(ValueError,"занят"):
            user.register(name.upper(),person,password,password)
        self.assertTrue(user.login(name,password))
        self.addCleanup(user.logout)
        self.assertEqual((user.user["id"],user.user["role_code"]),(uid,"employee"))
        with connection("migrator") as conn:
            verifier = one(conn,"SELECT password_hash FROM core.app_users WHERE id=%s",(uid,))
            self.assertTrue(verifier.startswith("scrypt:32768:8:1$") and password not in verifier)
            self.assertNotEqual(verifier,new_password_hash(password))
            event = conn.execute("""SELECT actor_id,changes FROM core.v_history
                WHERE entity_type='app_users' AND entity_id=%s AND action='INSERT'""",(uid,)).fetchone()
            self.assertEqual(event["actor_id"],uid)
            self.assertNotIn("password_hash",event["changes"])
        for login,full,digest in (("a!",person,verifier),(uuid4().hex,"123",verifier),(uuid4().hex,person,"plain")):
            with self.assertRaises(psycopg.errors.RaiseException):
                rows("SELECT api.register_employee(%s,%s,%s)",(login,full,digest),config=self.config)

    def test_admin_can_create_manager(self):
        name,password = uuid4().hex,uuid4().hex
        self.admin.save("create_user",None,dict(username=name,full_name="Новый руководитель",
                        role_code="observer",password=password),None)
        manager = Inventory(TEST_DB)
        self.assertTrue(manager.login(name,password))
        self.addCleanup(manager.logout)
        self.assertEqual(manager.user["role_code"],"observer")
        self.assertTrue(manager.overview())
        self.assertFalse(manager.allowed("create_user"))

    def test_demo_toggle_roles_and_revocation(self):
        initial = self.admin.demo_enabled()
        self.addCleanup(self.admin.set_demo_enabled,initial)
        self.admin.set_demo_enabled(True)
        from app.queries.catalog import ENUMS
        self.assertEqual(set(ENUMS["role_code"].split()), {"admin", "engineer", "observer", "employee"})
        for role in ("employee","engineer","observer","admin"):
            demo = Inventory(TEST_DB)
            self.assertTrue(demo.quick_login(role))
            self.assertEqual(demo.user["role_code"],role)
            self.assertEqual(demo.allowed("report_fault"), role == "employee")
            self.assertEqual(demo.allowed("create_request"), role in {"engineer", "admin"})
            self.assertEqual(demo.allowed("assign_request"), role == "admin")
            self.assertEqual(demo.allowed("retire_device"), role == "admin")
            if role!="admin":
                with self.assertRaises(AccessError):
                    demo.set_demo_enabled(False)
                with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                    change("set_demo_login",demo.user["id"],{"enabled":False},config=self.config,token=demo.token)
            demo.logout()
        demo.quick_login("observer")
        self.addCleanup(demo.logout)
        self.admin.set_demo_enabled(False)
        self.assertFalse(self.admin.demo_enabled())
        with self.assertRaises(psycopg.errors.RaiseException):
            rows("SELECT api.demo_sign_in('admin')",config=self.config)
        with self.assertRaises(psycopg.errors.InvalidAuthorizationSpecification):
            demo.overview()
        self.admin.set_demo_enabled(True)
        with self.assertRaises(psycopg.errors.InvalidAuthorizationSpecification):
            demo.overview()
        self.assertTrue(self.admin.overview())

    def test_engineer_queue_includes_only_own_and_unassigned_open_requests(self):
        engineer = Inventory(TEST_DB)
        self.assertTrue(engineer.login("engineer", os.environ["DEMO_ENGINEER_PASSWORD"]))
        self.addCleanup(engineer.logout)
        employee = self.employee()
        title = uuid4().hex
        payload = dict(device_id=self.device, title=title, description="Не работает сеть")
        free, mine, other = (employee.save("report_fault", None, payload, None)[1] for _ in range(3))
        for owner, ident in ((engineer, mine), (self.admin, other)):
            owner.save("claim_request", owner.get("requests", ident), {}, None)

        for key, expected in (("open", {free, mine, other}), ("queue", {free, mine}),
                              ("mine", {mine}), ("unassigned", {free})):
            with self.subTest(key=key):
                records = engineer.listing("requests", title, 0, key)
                self.assertEqual({row["id"] for row in records}, expected)

    def test_ownership_and_permissions(self):
        first,second = self.employee(),self.employee()
        payload = dict(device_id=self.device,title="Заявка сотрудника",description="Нет связи")
        key = str(uuid4())
        _,first_id = first.save("report_fault",None,payload,key)
        _,second_id = second.save("report_fault",None,payload,None)
        self.assertEqual([r["id"] for r in first.my_requests(0,20)],[first_id])
        self.assertEqual([r["id"] for r in second.my_requests(0,20)],[second_id])
        self.assertEqual(first.save("report_fault",None,payload,key)[1],first_id)
        self.assertFalse(first.read("SELECT * FROM report.v_my_requests WHERE id=%s",(second_id,)))
        self.assertIsNone(first.get("requests",second_id))
        for view in ("v_request_list","v_history","v_work","v_device_service_summary","v_users","v_maintenance_schedule"):
            with self.subTest(view=view):
                self.assertFalse(first.read(f"SELECT * FROM report.{view}"))
        with self.assertRaises(AccessError):
            first.save("triage_request",None,{},None)
        for action, actor in (("claim_request",first.user["id"]),("claim_request",self.admin.user["id"]),
                              ("report_fault",second.user["id"])):
            with self.subTest(action=action,actor=actor), self.assertRaises(psycopg.errors.InsufficientPrivilege):
                change(action,actor,{},second_id,config=self.config,token=first.token)
        with self.assertRaises(psycopg.errors.InsufficientPrivilege):
            first.read("SELECT id FROM core.service_requests")
        self.assertFalse(rows("SELECT * FROM report.v_request_list",config=self.config))
        self.assertFalse(rows("SELECT * FROM report.v_device_choices",config=self.config))
        self.assertFalse(first.read("SELECT * FROM report.v_device_inventory"))
        self.assertEqual(set(first.read("SELECT * FROM report.v_device_choices LIMIT 1")[0]),
                         {"id", "inventory_number", "name"})
        self.assertEqual(first.choices("device_id", "report_fault"), self.admin.choices("device_id", "create_request"))
        record = self.admin.get("requests",first_id)
        self.assertEqual((record["created_by"],record["status"],record["priority"],record["due_at"]),
                         (first.user["id"],"new",None,None))
        self.assertNotIn((first.user["id"],"Тест доступа"),self.admin.choices("assigned_to","assign_request"))
        self.admin.save("change_password",self.admin.get("users",first.user["id"]),{"password":uuid4().hex},None)
        with self.assertRaises(psycopg.errors.InvalidAuthorizationSpecification):
            first.my_requests(0,20)
        with self.assertRaises(psycopg.errors.InvalidAuthorizationSpecification):
            first.save("report_fault",None,payload,None)
        observer = Inventory(TEST_DB)
        self.assertTrue(observer.login("observer",os.environ["DEMO_OBSERVER_PASSWORD"]))
        self.addCleanup(observer.logout)
        self.assertIsNotNone(observer.get("requests",first_id))
        with self.assertRaises(psycopg.errors.InsufficientPrivilege):
            change("triage_request",observer.user["id"],{"expected_version":1,"priority":"high"},first_id,
                   config=self.config,token=observer.token)


class WebTests(unittest.TestCase):
    def setUp(self):
        self.client = create_app({"TESTING":True,"DATABASE":database_config("runtime",TEST_DB)}).test_client()

    def token(self):
        with self.client.session_transaction() as sess:
            return sess["csrf"]

    def login(self,login,key):
        self.client.get("/login")
        result = self.client.post("/login",data=dict(csrf=self.token(),username=login,password=os.environ["DEMO_"+key+"_PASSWORD"]))
        self.assertEqual(result.status_code,302)

    def test_observer_and_csrf(self):
        self.login("observer","OBSERVER")
        self.assertEqual(self.client.post("/action/create_request",data={"csrf":self.token()}).status_code,403)
        self.assertEqual(self.client.post("/action/create_request").status_code,400)
        self.assertEqual(self.client.get("/list/users").status_code,403)

    def test_revoked_session_requires_login_for_csv(self):
        self.login("observer","OBSERVER")
        with self.client.session_transaction() as sess:
            token = sess["db_token"]
        rows("SELECT api.sign_out()",config=database_config("runtime",TEST_DB),token=token)
        response = self.client.get("/reports?format=csv")
        self.assertEqual(response.status_code,302)
        self.assertTrue(response.location.endswith("/login"))

    def test_only_code_fields_are_translated(self):
        self.login("admin", "ADMIN")
        page = self.client.get("/list/users?q=admin").get_data(as_text=True)
        self.assertIn(">admin</a>", page)
        self.assertRegex(page, r"<td>\s*Администратор\s*</td>")

    def test_ticket_export_preserves_title_and_deadline(self):
        self.login("admin", "ADMIN")
        inventory = Inventory(TEST_DB)
        self.assertTrue(inventory.login("admin", os.environ["DEMO_ADMIN_PASSWORD"]))
        self.addCleanup(inventory.logout)
        device = inventory.listing("devices", "NET-001", 0, "in_service")[0]
        deadline = datetime(2030, 3, 5, 9, 15, tzinfo=timezone.utc)
        response = self.client.post("/action/create_request", data={
            "csrf": self.token(), "submission_key": str(uuid4()), "device_id": device["id"],
            "title": "new", "description": "Проверка выгрузки", "request_type": "fault",
            "priority": "normal", "due_at": deadline.isoformat(),
        })
        self.assertEqual(response.status_code, 302)
        ticket = int(response.location.rsplit("/", 1)[1])
        self.assertEqual(inventory.get("requests", ticket)["due_at"], deadline)
        page = self.client.get("/list/requests", query_string={"q": f"№ {ticket}"}).get_data(as_text=True)
        self.assertIn(f'href="/card/requests/{ticket}"', page)
        self.assertRegex(page, r"<td>\s*new\s*</td>")
        self.assertIn('class="badge new">Новая</span>', page)

        def exported_ticket(content):
            records = csv.DictReader(io.StringIO(content.decode("utf-8-sig")), delimiter=";")
            return next(row for row in records if row["№"] == str(ticket))

        response = self.client.get("/reports?kind=open&format=csv")
        self.assertEqual(response.status_code, 200)
        web_ticket = exported_ticket(response.data)
        self.assertEqual(web_ticket["Тема"], "new")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "open.csv"
            export_csv(path, REPORTS["open"][1].split(), inventory.report("open"))
            self.assertEqual(exported_ticket(path.read_bytes()), web_ticket)

    def test_stock_port_and_retired_device_actions(self):
        self.login("admin", "ADMIN")
        with connection("migrator") as conn:
            admin = one(conn, "SELECT id FROM report.v_users WHERE username='admin'")
            data = dict(device_data(conn), lifecycle_status="stock")
            device = call(conn, "register_device", admin, data)
            call(conn, "add_interface", admin, dict(device_id=device, name="eth0", kind="physical"))
        url = f"/card/devices/{device}"
        page = self.client.get(url).get_data(as_text=True)
        self.assertIn("Недоступен", page)
        self.assertNotIn("Подключить →", page)
        with connection("migrator") as conn:
            call(conn, "retire_device", admin, {"expected_version": 1}, device)
        for tab, action in [("requests", "create_request"), ("plans", "create_maintenance_task"),
                            ("connections", "connect_ports")]:
            response = self.client.get(url, query_string={"tab": tab})
            self.assertEqual(response.status_code, 200)
            self.assertNotIn(f"/action/{action}", response.get_data(as_text=True))

    def test_address_filter_pagination(self):
        from unittest.mock import patch
        from html import unescape
        import re
        self.login("admin","ADMIN")
        with connection() as conn:
            subnet = one(conn,"SELECT id FROM report.v_subnets WHERE network='10.42.0.0/24'::cidr")
        with patch("app.routes.web.PAGE",1):
            first = self.client.get("/list/addresses",query_string={"q":"10.42.0.","subnet_id":subnet})
            self.assertEqual(first.status_code,200)
            match = re.search(r'href="([^"]+)">Далее',first.get_data(as_text=True))
            self.assertIsNotNone(match)
            next_url = unescape(match.group(1))
            self.assertIn("q=10.42.0.",next_url)
            self.assertIn(f"subnet_id={subnet}",next_url)
            second = self.client.get(next_url)
            self.assertEqual(second.status_code,200)
            self.assertIn("Страница 2",second.get_data(as_text=True))

    def test_screens_forms_reports(self):
        self.login("admin","ADMIN")
        self.assertEqual(self.client.get("/").status_code,200)
        for key,s in SCREENS.items():
            with self.subTest(key=key):
                self.assertEqual(self.client.get("/list/"+key).status_code,200)
                self.assertEqual(self.client.get("/action/"+s.create).status_code,200)
        for key in REPORTS:
            with self.subTest(report=key):
                self.assertEqual(self.client.get("/reports?kind="+key).status_code,200)
                download = self.client.get("/reports?format=csv&kind="+key)
                self.assertEqual(download.status_code, 200)
                self.assertTrue(download.data.startswith(b"\xef\xbb\xbf"))
        for tab in ["main","interfaces","connections","addresses","requests","plans","history"]:
            self.assertEqual(self.client.get("/card/devices/1?tab="+tab).status_code,200)
