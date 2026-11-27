from app.services.database import rows

# Labels and read-only views for references shown on object cards.
REFERENCES = {
    "device_id": ("devices", "v_device_inventory", "inventory_number || ' · ' || name"),
    "model_id": ("models", "v_models", "manufacturer || ' · ' || name"),
    "location_id": ("locations", "v_locations", "path"),
    "parent_id": ("locations", "v_locations", "path"),
    "manufacturer_id": ("manufacturers", "v_manufacturers", "name"),
    "device_type_id": ("types", "v_device_types", "name"),
    "interface_id": ("interfaces", "v_interfaces", "port_name"),
    "port_a": ("interfaces", "v_interfaces", "port_name"),
    "port_b": ("interfaces", "v_interfaces", "port_name"),
    "subnet_id": ("subnets", "v_subnets", "name || ' · ' || network::text"),
    "request_id": ("requests", "v_request_list", "title"),
}
for field in ("responsible_user_id","assigned_to","created_by","assigned_by","performed_by"):
    REFERENCES[field] = ("users","v_users","full_name")


def history_fields(events, read=rows):
    """Resolve reference values in one query per reference field on this page."""
    hidden = {"id","submission_key","row_version","updated_at","operation_id"}
    references_by_field = dict(REFERENCES, port_1=REFERENCES["port_a"],
                               port_2=REFERENCES["port_b"], task_id=("plans","v_maintenance_schedule","work_type"))
    names = {}
    for key, (_,view,expression) in references_by_field.items():
        ids = {int(v) for e in events for v in e["changes"].get(key,[]) if v is not None}
        if ids:
            found = read(f"SELECT id,{expression} AS label FROM report.{view} WHERE id=ANY(%s)",(list(ids),))
            names[key] = {str(r["id"]):r["label"] for r in found}
    for event in events:
        event["changes"] = {key:[names.get(key,{}).get(str(v),v) for v in pair]
                            for key,pair in event["changes"].items() if key not in hidden}


def references(row, read=rows):
    result = {}
    for field, (section,view,expression) in REFERENCES.items():
        if row.get(field) is not None:
            label = read(f"SELECT {expression} AS label FROM report.{view} WHERE id=%s", (row[field],))
            if label:
                result[field] = (section,row[field],label[0]["label"])
    return result
