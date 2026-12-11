import csv
from datetime import date, datetime
from uuid import uuid4

import psycopg

from app.config import database_config, timezone
from app.queries.catalog import ACTIONS, CODES, ENUMS, LABELS, LOOKUPS, SCREENS
from app.queries.details import history_fields, references
from app.queries.reports import REPORTS
from app.services.database import change, new_password_hash, register_employee, rows, sign_in
from app.services.permissions import ACTION_SCREEN, allowed_for


class AccessError(ValueError):
    pass


RELATED = {
    "devices": {
        "interfaces": ("v_interfaces", "device_id=%s"),
        "connections": ("v_active_connections", "%s IN (device_a,device_b)"),
        "addresses": ("v_ip_assignments", "device_id=%s"),
        "requests": ("v_request_list", "device_id=%s"),
        "plans": ("v_maintenance_schedule", "device_id=%s"),
        "history": ("v_device_history", "device_id=%s"),
    },
    "requests": {
        "works": ("v_work", "request_id=%s"),
        "history": ("v_request_history", "request_id=%s"),
    },
}

ERRORS = {
    "23505": "Значение уже используется.",
    "23503": "Связанная запись отсутствует или используется другими записями.",
    "23514": "Одно из значений выходит за допустимые пределы.",
    "23502": "Заполните обязательные поля.",
    "23P01": "Диапазон пересекается с существующей подсетью.",
    "42501": "У текущей роли нет прав на эту операцию.",
    "28000": "Сеанс завершён. Войдите снова.",
    "40001": "Данные недавно изменились. Обновите карточку.",
    "40P01": "Данные недавно изменились. Обновите карточку.",
}


def error_text(exc, action=None):
    if isinstance(exc, KeyError) and exc.args == ("RUNTIME_PASSWORD",):
        return "В файле .env отсутствует RUNTIME_PASSWORD. Сначала настройте базу проекта."
    if isinstance(exc, ValueError):
        return str(exc)
    if isinstance(exc, psycopg.Error):
        if action == "connect_ports" and exc.sqlstate in {"23505", "40001"}:
            return "Один из портов уже занят. Список свободных портов обновлён."
        if exc.sqlstate == "P0001":
            return exc.diag.message_primary
        if (exc.sqlstate or "").startswith("22"):
            return "Проверьте формат введённых данных."
        if isinstance(exc, psycopg.OperationalError) and not exc.sqlstate:
            return "Нет соединения с PostgreSQL. Проверьте, запущен ли контейнер базы в Docker Desktop."
        return ERRORS.get(exc.sqlstate, "База данных не смогла выполнить операцию.")
    return "Не удалось выполнить операцию."


def display(value, field=None):
    if value is None or value == "":
        return "—"
    if isinstance(value,str) and field:
        # Audit changes store column values as text.
        if field.endswith("_at"):
            value = datetime.fromisoformat(value)
        elif field.endswith("_date"):
            value = date.fromisoformat(value)
        elif field.startswith("is_") and value in ("true","false"):
            value = value=="true"
    if isinstance(value, bool):
        return "Да" if value else "Нет"
    if isinstance(value, datetime):
        return value.astimezone(timezone()).strftime("%d.%m.%Y %H:%M")
    if isinstance(value, date):
        return value.strftime("%d.%m.%Y")
    if field in {"status","role_code","request_type","priority","kind","lifecycle_status",
                 "technical_condition","action","entity_type"}:
        return CODES.get(str(value), str(value))
    return str(value)


class Inventory:
    """Read and update the inventory through the application's PostgreSQL role."""

    def __init__(self, database=None):
        self.home_database = self.database = database
        self.demonstration = False
        self.user = None
        self.token = None

    def read(self, sql, args=()):
        return rows(sql, args, config=database_config(database=self.database), token=self.token)

    def login(self, username, password):
        self.logout()
        return self.accept_token(sign_in(username,password,database_config(database=self.database)))

    def accept_token(self,token):
        self.token = token
        match = self.read("SELECT * FROM api.session_user_info()") if self.token else []
        self.user = match[0] if match else None
        return self.user is not None

    def logout(self):
        try:
            if self.token:
                self.read("SELECT api.sign_out()")
        except psycopg.errors.InvalidAuthorizationSpecification:
            pass
        finally:
            self.user = self.token = None
            self.database = self.home_database
            self.demonstration = False

    def register(self,login,person,password,confirmation):
        return register_employee(login,person,password,confirmation,database_config(database=self.home_database))

    def demo_enabled(self):
        return self.read("SELECT api.demo_login_enabled() AS enabled")[0]["enabled"]

    def quick_login(self,role):
        self.logout()
        home = database_config(database=self.home_database)["dbname"]
        if home not in ("netinfra_dev","netinfra_demo","netinfra_test") or not self.demo_enabled():
            raise ValueError("Быстрый вход выключен.")
        target = "netinfra_test" if home=="netinfra_test" else "netinfra_demo"
        token = rows("SELECT api.demo_sign_in(%s) AS token",(role,),config=database_config(database=target))[0]["token"]
        self.database = target
        try:
            self.demonstration = self.accept_token(token)
            return self.demonstration
        except psycopg.Error:
            self.logout()
            raise

    def set_demo_enabled(self,enabled):
        if not self.user or self.user["role_code"]!="admin":
            raise AccessError("Настройки доступны администратору.")
        change("set_demo_login",self.user["id"],{"enabled":enabled},config=database_config(database=self.database),token=self.token)

    def my_requests(self, page, size):
        return self.read("""SELECT * FROM report.v_my_requests
            ORDER BY id DESC LIMIT %s OFFSET %s""", (size+1,page*size))

    def allowed(self, action, record=None):
        return self.user is not None and allowed_for(self.user, action, record)

    def get(self, section, ident):
        view = SCREENS[section].view
        result = self.read(f"SELECT * FROM report.{view} WHERE id=%s", (ident,))
        return result[0] if result else None

    def overview(self):
        counts = self.read("""SELECT
          (SELECT count(*) FROM report.v_device_inventory WHERE lifecycle_status='in_service') AS devices,
          (SELECT count(*) FROM report.v_active_connections) AS connections,
          (SELECT count(*) FROM report.v_request_list WHERE overdue) AS overdue,
          (SELECT count(*) FROM report.v_request_list WHERE is_open) AS open,
          (SELECT count(*) FROM report.v_request_list WHERE is_open AND assigned_to=%s) AS mine
        """, (self.user["id"],))[0]
        tickets = self.read("""SELECT id,title,inventory_number,status,priority,assignee,due_at,overdue
            FROM report.v_request_list WHERE is_open ORDER BY overdue DESC,due_at NULLS LAST,id LIMIT 8""")
        plans = self.read("""SELECT id,work_type,inventory_number,planned_at,responsible,status
            FROM report.v_maintenance_schedule WHERE planned_at>=now() AND status NOT IN ('closed','cancelled')
            ORDER BY planned_at,id LIMIT 8""")
        return counts, tickets, plans

    def listing(self, section, search, page, filter_name, page_size=30):
        screen = SCREENS[section]
        clauses, args = [], []
        if search:
            value = search.replace("\\","\\\\").replace("%","\\%").replace("_","\\_")
            terms = [f"{col}::text ILIKE %s" for col in screen.search.split()]
            args = ["%"+value+"%"] * len(terms)
            if section == "addresses":
                terms += ["host(address) LIKE %s", "network::text ILIKE %s"]
                args += [value+"%", "%"+value+"%"]
            if section == "requests":
                terms.append("id::text=%s")
                args.append(search.removeprefix("№").strip())
            clauses.append("("+" OR ".join(terms)+")")
        if section == "devices" and filter_name in (*ENUMS["lifecycle_status"].split(),"retired"):
            clauses.append("lifecycle_status=%s")
            args.append(filter_name)
        elif section == "devices" and filter_name in ENUMS["technical_condition"].split():
            clauses.append("technical_condition=%s")
            args.append(filter_name)
        elif section == "requests" and filter_name == "mine":
            clauses.append("assigned_to=%s AND is_open")
            args.append(self.user["id"])
        elif section == "requests" and filter_name == "overdue":
            clauses.append("overdue")
        elif section == "requests" and filter_name == "open":
            clauses.append("is_open")
        elif section == "interfaces" and filter_name == "free":
            clauses.append("is_free")
        where = " WHERE "+" AND ".join(clauses) if clauses else ""
        return self.read(f"SELECT * FROM report.{screen.view}{where} ORDER BY id LIMIT %s OFFSET %s",
                         (*args, page_size+1, page*page_size))

    def ports(self, device):
        return self.read("""SELECT i.*,c.id AS link_id,
              CASE WHEN c.port_a=i.id THEN c.endpoint_b ELSE c.endpoint_a END AS peer,
              CASE WHEN c.port_a=i.id THEN c.device_b ELSE c.device_a END AS peer_device,
              CASE WHEN i.is_archived THEN 'Архивирован' WHEN c.id IS NOT NULL THEN 'Подключён'
                   WHEN i.is_free THEN 'Свободен' ELSE 'Недоступен' END AS port_status
            FROM report.v_interfaces i LEFT JOIN report.v_active_connections c ON i.id IN (c.port_a,c.port_b)
            WHERE i.device_id=%s ORDER BY i.kind='logical',i.name,i.id""", (device,))

    def available_ports(self):
        return self.read("""SELECT i.id,i.device_id,i.name,
                   d.inventory_number || ' · ' || d.name AS device
            FROM report.v_interfaces i JOIN report.v_device_inventory d ON d.id=i.device_id
            WHERE i.is_free ORDER BY d.inventory_number,i.name""")

    def related(self, section, tab, ident, page=0):
        view, where = RELATED[section][tab]
        records = self.read(f"SELECT * FROM report.{view} WHERE {where} ORDER BY id DESC LIMIT 51 OFFSET %s", (ident,page*50))
        if tab == "history":
            history_fields(records, self.read)
            for item in records:
                changes = item["changes"]
                item["summary"] = "\n".join(
                    f"{LABELS.get(key,key)}: {display(pair[0],key)} → {display(pair[1],key)}"
                    for key,pair in changes.items()
                ) or "Изменение записи"
        return records

    def references(self, entry):
        return references(entry, self.read)

    def work_requests(self):
        condition = "" if self.user["role_code"]=="admin" else " AND assigned_to=%s"
        args = () if not condition else (self.user["id"],)
        return self.read("""SELECT id,title,row_version FROM report.v_request_list
            WHERE status='in_progress'""" + condition + " ORDER BY id",args)

    def choices(self, field, action, current=None):
        if action == "report_fault" and field == "device_id":
            return [(r["id"], f"{r['inventory_number']} · {r['name']}") for r in self.read(
                "SELECT * FROM report.v_employee_devices ORDER BY inventory_number,id")]
        if field in ENUMS:
            if field == "is_active":
                return [("true","Да"),("false","Нет")]
            return [(code,CODES[code]) for code in ENUMS[field].split()]
        view, label, where = LOOKUPS[field]
        params = []
        if field == "responsible_user_id" and "maintenance_task" in action:
            where += " AND role_code IN ('admin','engineer')"
            if self.user["role_code"] != "admin":
                where += " AND id=%s"
                params.append(self.user["id"])
        if field == "request_id" and self.user["role_code"] != "admin":
            where += " AND assigned_to=%s"
            params.append(self.user["id"])
        if current is not None and field in ("model_id","manufacturer_id","device_type_id","parent_id"):
            where = f"({where}) OR id=%s"
            params.append(current)
        return [(entry["id"],entry["label"]) for entry in self.read(
            f"SELECT id,{label} AS label FROM report.{view} WHERE {where} ORDER BY label,id", params)]

    def save(self, action, record, values, submission_key):
        session = self.read("SELECT * FROM api.session_user_info()") if self.user else []
        if not session or not allowed_for(session[0], action):
            raise AccessError("У текущей роли нет прав на эту операцию.")
        active_user = session[0]
        if record and not allowed_for(active_user, action, record):
            raise AccessError("Операция недоступна для этой записи.")
        payload = {}
        for spec in ACTIONS[action][1].split():
            key = spec.rstrip("?")
            value = values.get(key)
            value = value.strip() if isinstance(value, str) and key != "password" else value
            if not value and not spec.endswith("?"):
                raise ValueError(f"Заполните поле «{LABELS.get(key,key)}».")
            if value and key in ("planned_at","due_at"):
                try:
                    value = datetime.fromisoformat(value).replace(tzinfo=timezone()).isoformat()
                except ValueError:
                    raise ValueError(f"Введите «{LABELS[key]}» в формате ГГГГ-ММ-ДД ЧЧ:ММ.") from None
            if key == "password":
                payload["password_hash"] = new_password_hash(value)
            else:
                payload[key] = value or None
        payload["expected_version"] = record.get("row_version") if record else None
        if action == "add_work_log":
            if "request_version" in values:
                payload["expected_version"] = values["request_version"]
            else:
                request = self.get("requests",payload["request_id"])
                payload["expected_version"] = request["row_version"] if request else None
        if action in ("create_request","report_fault"):
            payload["submission_key"] = submission_key or str(uuid4())
        result = change(action, active_user["id"], payload, record["id"] if record else None,
                        config=database_config(database=self.database), token=self.token)
        target = "requests" if action == "start_maintenance_task" else ACTION_SCREEN[action]
        return target, None if action in ("disconnect_link","release_ip") else result

    def report(self, key, args=()):
        return self.read(REPORTS[key][2], args)


def export_csv(path, columns, records):
    with open(path, "w", encoding="utf-8-sig", newline="") as output:
        writer = csv.writer(output, delimiter=";")
        writer.writerow([LABELS.get(col,col) for col in columns])
        for record in records:
            values = [display(record.get(col),col) for col in columns]
            writer.writerow(["'"+v if v.lstrip().startswith(("=","+","-","@")) or v.startswith(("\t","\r","\n")) else v for v in values])
