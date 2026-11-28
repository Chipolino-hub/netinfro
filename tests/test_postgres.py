import os
import unittest
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row

from app import create_app
from app.config import database_config
from app.queries.catalog import SCREENS
from app.queries.reports import REPORTS
from app.services.database import call, change, rows, sign_in
from desktop.data import AccessError, Inventory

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

    def test_retirement_and_row_version(self):
        self.refused(lambda:self.run_op("retire_device",{"expected_version":1},self.device),["P0001"])
        self.run_op("set_device_condition",dict(expected_version=1,technical_condition="unknown"),self.device)
        self.refused(lambda:self.run_op("set_device_condition",dict(expected_version=1,technical_condition="operational"),self.device),["P0001"])

    def test_idempotent_request(self):
        req,data = self.make_request()
        self.assertEqual(self.run_op("create_request",data),req)
        self.refused(lambda:self.run_op("create_request",dict(data,title="Другая тема")),["P0001"])
        self.refused(lambda:call(self.conn,"create_request",self.engineer,data),["P0001"])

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
        record = self.admin.get("requests",first_id)
        self.assertEqual((record["created_by"],record["status"],record["priority"],record["due_at"]),
                         (first.user["id"],"new",None,None))
        self.assertNotIn((first.user["id"],"Тест доступа"),self.admin.choices("assigned_to","assign_request"))
        self.admin.save("change_password",self.admin.get("users",first.user["id"]),{"password":uuid4().hex},None)
        self.assertFalse(first.my_requests(0,20))
        with self.assertRaises(AccessError):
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
                csv = self.client.get("/reports?format=csv&kind="+key)
                self.assertEqual(csv.status_code,200)
                self.assertTrue(csv.data.startswith(b"\xef\xbb\xbf"))
        for tab in ["main","interfaces","connections","addresses","requests","plans","history"]:
            self.assertEqual(self.client.get("/card/devices/1?tab="+tab).status_code,200)
