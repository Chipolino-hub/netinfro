from app.queries.catalog import ADMIN_SCREENS, SCREENS


ACTION_SCREEN = {name:key for key,s in SCREENS.items() for name in (s.create+" "+s.actions).split()}
ACTION_SCREEN["report_fault"] = "requests"


def allowed_for(user, name, row=None):
    role = user["role_code"]
    if name == "report_fault":
        return role == "employee"
    if role not in ("admin", "engineer"):
        return False
    if ACTION_SCREEN[name] in ADMIN_SCREENS or name in ("assign_request","retire_device"):
        if role != "admin":
            return False
    if row is None:
        return True
    if ACTION_SCREEN[name]=="requests":
        status = row["status"]
        if status in ("closed","cancelled"):
            return False
        if name=="claim_request":
            return row["assigned_to"] is None
        if name!="assign_request" and role!="admin" and user["id"]!=row["assigned_to"]:
            return False
        required = {"start_request":"new","resume_request":"waiting","pause_request":"in_progress","close_request":"in_progress"}
        if name in required:
            return status==required[name] and row["assigned_to"] is not None
    if ACTION_SCREEN[name]=="plans" and (row["status"]!="planned" or (role!="admin" and row["responsible_user_id"]!=user["id"])):
        return False
    if ACTION_SCREEN[name]=="devices" and row["lifecycle_status"]=="retired":
        return False
    return True
