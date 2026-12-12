from uuid import uuid4

import psycopg

from app.config import database_config
from app.queries.catalog import ENUMS, LABELS, SCREENS, search_filter
from app.queries.details import RELATED, available_ports, device_ports, history_fields, references
from app.queries.reports import REPORTS
from app.services.database import change, register_employee, rows, sign_in
from app.services.forms import action_data, field_options, work_requests
from app.services.permissions import ACTION_SCREEN, allowed_for
from app.services.presentation import display, write_csv


class AccessError(ValueError):
    pass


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
        token = sign_in(username, password, database_config(database=self.home_database))
        return self.accept_token(token)

    def accept_token(self, token, *, demo_database=None):
        if not token:
            return False
        database = demo_database or self.home_database
        match = rows("SELECT * FROM api.session_user_info()", config=database_config(database=database), token=token)
        if not match:
            return False
        self.user = match[0]
        self.token = token
        self.database = database
        self.demonstration = demo_database is not None
        return True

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

    def register(self, login, person, password, confirmation):
        return register_employee(login, person, password, confirmation, database_config(database=self.home_database))

    def demo_enabled(self):
        return self.read("SELECT api.demo_login_enabled() AS enabled")[0]["enabled"]

    def quick_login(self, role):
        self.logout()
        home = database_config(database=self.home_database)["dbname"]
        if home not in ("netinfra_dev", "netinfra_demo", "netinfra_test") or not self.demo_enabled():
            raise ValueError("Быстрый вход выключен.")
        target = "netinfra_test" if home == "netinfra_test" else "netinfra_demo"
        result = rows("SELECT api.demo_sign_in(%s) AS token", (role,), config=database_config(database=target))
        return self.accept_token(result[0]["token"], demo_database=target)

    def set_demo_enabled(self, enabled):
        if not self.user or self.user["role_code"] != "admin":
            raise AccessError("Настройки доступны администратору.")
        change("set_demo_login", self.user["id"], {"enabled": enabled},
               config=database_config(database=self.database), token=self.token)

    def my_requests(self, page, size):
        return self.read("""SELECT * FROM report.v_my_requests
            ORDER BY id DESC LIMIT %s OFFSET %s""", (size+1,page*size))

    def allowed(self, action, record=None):
        return self.user is not None and allowed_for(self.user, action, record)

    def get(self, section, ident):
        view = SCREENS[section].view
        result = self.read(f"SELECT * FROM report.{view} WHERE id=%s", (ident,))
        return result[0] if result else None

    @property
    def queue_filter(self):
        return "queue" if self.user["role_code"] == "engineer" else "open"

    def overview(self):
        counts = self.read("""SELECT
          (SELECT count(*) FROM report.v_device_inventory WHERE lifecycle_status='in_service') AS devices,
          (SELECT count(*) FROM report.v_active_connections) AS connections,
          (SELECT count(*) FROM report.v_maintenance_schedule WHERE overdue) AS late_plans,
          count(*) AS open,
          count(*) FILTER (WHERE overdue) AS overdue,
          count(*) FILTER (WHERE assigned_to IS NULL) AS unassigned,
          count(*) FILTER (WHERE assigned_to=%s) AS mine
          FROM report.v_request_list WHERE is_open
        """, (self.user["id"],))[0]
        tickets = self.listing("requests", "", 0, self.queue_filter, 8)[:8]
        plans = self.listing("plans", "", 0, "upcoming", 8)[:8]
        return counts, tickets, plans

    def listing(self, section, search, page, filter_name, page_size=30):
        screen = SCREENS[section]
        clauses, args = [], []
        if search:
            condition, args = search_filter(section, search)
            clauses.append(condition)
        if section == "devices" and filter_name in (*ENUMS["lifecycle_status"].split(),"retired"):
            clauses.append("lifecycle_status=%s")
            args.append(filter_name)
        elif section == "devices" and filter_name in ENUMS["technical_condition"].split():
            clauses.append("technical_condition=%s")
            args.append(filter_name)
        elif section == "requests" and filter_name == "mine":
            clauses.append("assigned_to=%s AND is_open")
            args.append(self.user["id"])
        elif section == "requests" and filter_name == "queue":
            clauses.append("is_open AND (assigned_to=%s OR assigned_to IS NULL)")
            args.append(self.user["id"])
        elif section == "requests" and filter_name == "unassigned":
            clauses.append("is_open AND assigned_to IS NULL")
        elif section in ("requests", "plans") and filter_name == "overdue":
            clauses.append("overdue")
        elif section == "requests" and filter_name == "open":
            clauses.append("is_open")
        elif section == "plans" and filter_name == "upcoming":
            clauses.append("planned_at >= now() AND status NOT IN ('closed','cancelled')")
        elif section == "interfaces" and filter_name == "free":
            clauses.append("is_free")
        order = "id"
        if section == "requests" and filter_name:
            order = "due_at NULLS LAST, id"
        elif section == "plans" and filter_name:
            order = "planned_at, id"
        where = " WHERE "+" AND ".join(clauses) if clauses else ""
        return self.read(f"SELECT * FROM report.{screen.view}{where} ORDER BY {order} LIMIT %s OFFSET %s",
                         (*args, page_size+1, page*page_size))

    def ports(self, device):
        return device_ports(device, self.read)

    def available_ports(self):
        return available_ports(self.read)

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
        return work_requests(self.user, self.read)

    def choices(self, field, action, current=None):
        return field_options(field, action, current, self.user, self.read)

    def save(self, action, record, values, submission_key):
        session = self.read("SELECT * FROM api.session_user_info()") if self.user else []
        if not session or not allowed_for(session[0], action):
            raise AccessError("У текущей роли нет прав на эту операцию.")
        active_user = session[0]
        if record and not allowed_for(active_user, action, record):
            raise AccessError("Операция недоступна для этой записи.")
        payload = action_data(action, values)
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
        write_csv(output, columns, records)
