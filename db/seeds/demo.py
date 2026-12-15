import os
import secrets
from datetime import datetime
from uuid import uuid4

from app.config import timezone
from app.services.database import call, new_password_hash
from db.seeds.campus import populate_network
from db.seeds.service import populate_service


def create_staff(conn):
    admin = conn.execute("SELECT nextval(pg_get_serial_sequence('core.app_users','id'))").fetchone()[0]
    conn.execute("SELECT set_config('netinfra.actor',%s,true), set_config('netinfra.operation',%s,true)",
                 (str(admin), str(uuid4())))
    conn.execute("""INSERT INTO core.app_users(id,username,full_name,role_code,password_hash)
                    VALUES (%s,'admin','Анна Волкова','admin',%s)""",
                 (admin, new_password_hash(os.environ["DEMO_ADMIN_PASSWORD"])))
    for login, name, role, key in [
        ("engineer", "Михаил Орлов", "engineer", "ENGINEER"),
        ("observer", "Ирина Белова", "observer", "OBSERVER"),
        ("engineer2", "Денис Котов", "engineer", "SECOND_ENGINEER"),
    ]:
        call(conn, "create_user", admin, dict(username=login, full_name=name, role_code=role,
                                             password_hash=new_password_hash(os.environ[f"DEMO_{key}_PASSWORD"])))


def add_employee(conn, login, name):
    return conn.execute("SELECT api.register_employee(%s,%s,%s)",
                        (login, name, new_password_hash(secrets.token_urlsafe(32)))).fetchone()[0]


def populate(conn, demo_profiles):
    users = dict(conn.execute("""SELECT username,id FROM core.app_users
                                 WHERE username IN ('admin','engineer','engineer2')"""))
    if demo_profiles:
        users["demo_employee"] = conn.execute("SELECT id FROM core.app_users WHERE username='demo_employee'").fetchone()[0]
        users["teacher"] = add_employee(conn, "v.smirnov", "Виктор Смирнов")
    now = datetime.now(timezone())
    devices = populate_network(conn, users, now.date())
    populate_service(conn, users, devices, now)
