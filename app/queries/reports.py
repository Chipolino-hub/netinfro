from datetime import date, datetime, time, timedelta
from app.config import timezone

REPORTS = {
    "inventory": ("Оборудование по местам и состояниям", "location device_type lifecycle_status technical_condition count",
                  "SELECT location,device_type,lifecycle_status,technical_condition,count(*) AS count FROM report.v_device_inventory GROUP BY 1,2,3,4 ORDER BY 1,2,3,4"),
    "links": ("Текущие соединения", "endpoint_a endpoint_b medium label", "SELECT * FROM report.v_active_connections ORDER BY id"),
    "ports": ("Свободные порты", "inventory_number port_name connector_type speed_mbps", "SELECT * FROM report.v_interfaces WHERE is_free ORDER BY port_name"),
    "ip": ("Адреса подсетей", "network address port_name", "SELECT * FROM report.v_ip_assignments ORDER BY network,address"),
    "open": ("Открытые заявки", "id inventory_number title assignee due_at overdue", "SELECT * FROM report.v_request_list WHERE is_open ORDER BY due_at NULLS LAST,id"),
    "late": ("Просроченные заявки", "id inventory_number title assignee due_at", "SELECT * FROM report.v_request_list WHERE overdue ORDER BY due_at,id"),
    "work": ("Трудозатраты за период", "inventory_number performer minutes", """SELECT inventory_number,performer,sum(duration_minutes) AS minutes FROM report.v_work
              WHERE performed_at >= %s AND performed_at < %s GROUP BY device_id,inventory_number,performed_by,performer ORDER BY inventory_number,performer"""),
    "plans": ("Плановое обслуживание", "inventory_number work_type planned_at responsible status overdue", "SELECT * FROM report.v_maintenance_schedule ORDER BY planned_at,id"),
    "late_plans": ("Просроченное обслуживание", "inventory_number work_type planned_at responsible", "SELECT * FROM report.v_maintenance_schedule WHERE overdue ORDER BY planned_at,id"),
    "summary": ("Обслуживание устройств", "inventory_number request_count open_count cancelled_count minutes", "SELECT * FROM report.v_device_service_summary ORDER BY inventory_number"),
}


def period(args):
    today = datetime.now(timezone()).date()
    start = date.fromisoformat(args.get("start") or today.replace(day=1).isoformat())
    end = date.fromisoformat(args.get("end") or (today + timedelta(days=1)).isoformat())
    if end <= start:
        raise ValueError("Конец периода должен быть позже начала.")
    return tuple(datetime.combine(day, time.min, timezone()) for day in (start, end))
