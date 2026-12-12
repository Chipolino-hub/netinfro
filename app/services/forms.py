from datetime import datetime

from app.config import timezone
from app.queries.catalog import ACTIONS, ENUMS, LABELS, LOOKUPS
from app.services.database import new_password_hash
from app.services.presentation import display


def action_data(action, values):
    """Only copy fields declared for this operation. Clients supply version and submission keys."""
    data = {}
    for spec in ACTIONS[action][1].split():
        key = spec.rstrip("?")
        value = values.get(key)
        if isinstance(value, str) and key != "password":
            value = value.strip()
        if value is None or value == "":
            if not spec.endswith("?"):
                raise ValueError(f"Заполните поле «{LABELS[key]}».")
            data[key] = None
        elif key == "password":
            data["password_hash"] = new_password_hash(value)
        elif key in ("planned_at", "due_at"):
            try:
                moment = datetime.fromisoformat(value)
            except ValueError:
                raise ValueError(f"Проверьте дату и время в поле «{LABELS[key]}».") from None
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=timezone())
            data[key] = moment.isoformat()
        else:
            data[key] = value
    return data


def field_options(field, action, current, user, read):
    if field in ENUMS:
        return [(code, display(code, field)) for code in ENUMS[field].split()]
    if action == "report_fault" and field == "device_id":
        devices = read("SELECT * FROM report.v_employee_devices ORDER BY inventory_number, id")
        return [(row["id"], f"{row['inventory_number']} · {row['name']}") for row in devices]

    view, label, where = LOOKUPS[field]
    params = []
    if field == "responsible_user_id" and "maintenance_task" in action:
        where += " AND role_code IN ('admin','engineer')"
        if user["role_code"] != "admin":
            where += " AND id=%s"
            params.append(user["id"])
    if field == "request_id" and user["role_code"] != "admin":
        where += " AND assigned_to=%s"
        params.append(user["id"])
    # Keep a saved reference visible when its catalog entry has since been deactivated.
    if current is not None and field in ("model_id", "manufacturer_id", "device_type_id", "parent_id"):
        where = f"({where}) OR id=%s"
        params.append(current)
    options = read(f"SELECT id, {label} AS label FROM report.{view} WHERE {where} ORDER BY label, id", params)
    return [(row["id"], row["label"]) for row in options]


def work_requests(user, read):
    query = "SELECT id, title, row_version FROM report.v_request_list WHERE status='in_progress'"
    params = []
    if user["role_code"] != "admin":
        query += " AND assigned_to=%s"
        params.append(user["id"])
    return read(query + " ORDER BY id", params)
