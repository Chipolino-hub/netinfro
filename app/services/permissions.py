from app.queries.catalog import ADMIN_SCREENS, SCREENS


ACTION_SCREEN = {
    action: section
    for section, screen in SCREENS.items()
    for action in (screen.create + " " + screen.actions).split()
}
ACTION_SCREEN["report_fault"] = "requests"

REQUEST_STATES = {
    "start_request": "new",
    "resume_request": "waiting",
    "pause_request": "in_progress",
    "close_request": "in_progress",
    "add_work_log": "in_progress",
}


def allowed_for(user, name, row=None):
    """Check a menu action, or its target record (the parent for a new related record)."""
    role = user["role_code"]
    if name == "report_fault":
        return role == "employee"
    if role not in ("admin", "engineer") or name not in ACTION_SCREEN:
        return False

    section = ACTION_SCREEN[name]
    admin = role == "admin"
    if not admin and (section in ADMIN_SCREENS or name in ("assign_request", "retire_device")):
        return False
    if row is None:
        return True

    if name in ("add_interface", "connect_ports", "create_request", "create_maintenance_task"):
        return row["lifecycle_status"] != "retired"

    if section == "requests" or name == "add_work_log":
        if row["status"] in ("closed", "cancelled"):
            return False
        if name == "claim_request":
            return row["assigned_to"] is None
        if not admin and row["assigned_to"] != user["id"]:
            return False
        if name in REQUEST_STATES:
            return row["status"] == REQUEST_STATES[name] and row["assigned_to"] is not None
        return True

    if section == "plans":
        return row["status"] == "planned" and (admin or row["responsible_user_id"] == user["id"])
    if name == "update_work_log":
        if row["request_status"] in ("closed", "cancelled"):
            return False
        return admin or row["performed_by"] == row["assigned_to"] == user["id"]
    if section in ("devices", "interfaces") and row["lifecycle_status"] == "retired":
        return False
    if name == "archive_interface":
        return not row["is_archived"]
    if name == "deactivate_subnet":
        return row["is_active"]
    return True
