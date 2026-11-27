import csv
import io
import secrets
from datetime import datetime
from uuid import uuid4

from flask import Blueprint, Response, abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash
from app.config import timezone
from app.queries.catalog import ACTIONS, ADMIN_SCREENS, ENUMS, LABELS, LOOKUPS, SCREENS
from app.queries.reports import REPORTS, period
from app.queries.details import history_fields, references
from app.services.database import change, rows

bp = Blueprint("web", __name__)
PAGE = 25
ACTION_SCREEN = {name:key for key,s in SCREENS.items() for name in (s.create+" "+s.actions).split()}


def allowed(name, row=None):
    role = g.user["role_code"]
    if role == "observer":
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
        if name!="assign_request" and role!="admin" and g.user["id"]!=row["assigned_to"]:
            return False
        required = {"start_request":"new","resume_request":"waiting","pause_request":"in_progress","close_request":"in_progress"}
        if name in required:
            return status==required[name] and row["assigned_to"] is not None
    if ACTION_SCREEN[name]=="plans" and (row["status"]!="planned" or (role!="admin" and row["responsible_user_id"]!=g.user["id"])):
        return False
    if ACTION_SCREEN[name]=="devices" and row["lifecycle_status"]=="retired":
        return False
    return True


@bp.route("/login", methods=["GET","POST"])
def login():
    if request.method=="POST":
        users = rows("SELECT * FROM api.authenticate(%s)", (request.form.get("username",""),))
        if users and check_password_hash(users[0]["password_hash"], request.form.get("password","")):
            session.clear()
            session.update(uid=users[0]["id"], csrf=secrets.token_urlsafe(32))
            return redirect(url_for("web.home"))
        flash("Проверьте логин и пароль.", "error")
    return render_template("login.html",title="Вход")


@bp.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("web.login"))


@bp.get("/")
def home():
    counts = rows("""SELECT (SELECT count(*) FROM report.v_device_inventory) AS devices,
       (SELECT count(*) FROM report.v_active_connections) AS connections,
       (SELECT count(*) FROM report.v_request_list WHERE is_open) AS requests,
       (SELECT count(*) FROM report.v_maintenance_schedule WHERE overdue) AS plans""")[0]
    recent = rows("SELECT * FROM report.v_request_list WHERE is_open ORDER BY due_at NULLS LAST,id LIMIT 6")
    upcoming = rows("""SELECT * FROM report.v_maintenance_schedule WHERE planned_at>=now()
        AND status NOT IN ('closed','cancelled') ORDER BY planned_at,id LIMIT 5""")
    return render_template("home.html",upcoming=upcoming, title="Обзор инфраструктуры", counts=counts, recent=recent)


def screen(key):
    if key not in SCREENS:
        abort(404)
    if key in ADMIN_SCREENS and g.user["role_code"]!="admin":
        abort(403)
    return SCREENS[key]


def record(section, ident):
    s = screen(section)
    found = rows(f"SELECT * FROM report.{s.view} WHERE id=%s", (ident,))
    if not found:
        abort(404)
    return found[0]


def get_page():
    page = request.args.get("page", 1, type=int)
    return max(1, min(page, 1000000))


FILTERS = {"devices":{"location_id":"%s::bigint=ANY(ancestors)", "device_type_id":"device_type_id=%s::bigint",
                      "lifecycle_status":"lifecycle_status=%s", "technical_condition":"technical_condition=%s"},
           "addresses":{"subnet_id":"subnet_id=%s::bigint"}, "interfaces":{"is_free":"is_free=%s::boolean"},
           "requests":{"assigned_to":"assigned_to=%s::bigint","status":"status=%s", "overdue":"overdue=%s::boolean"},
           "plans":{"overdue":"overdue=%s::boolean","responsible_user_id":"responsible_user_id=%s::bigint"}}


def choices(key, action=""):
    if key in ENUMS:
        return [(v, v if v not in ("true","false") else ("Да" if v=="true" else "Нет")) for v in ENUMS[key].split()]
    if key=="status":
        return [(v,v) for v in "new in_progress waiting closed cancelled".split()]
    if key in ("is_free","overdue"):
        return [("true","Да"),("false","Нет")]
    view, label, where = LOOKUPS[key]
    params = []
    if key=="responsible_user_id" and "maintenance_task" in action:
        where += " AND role_code<>'observer'"
        if g.user["role_code"]!="admin":
            where += " AND id=%s"
            params.append(g.user["id"])
    if key=="request_id" and g.user["role_code"]!="admin":
        where += " AND assigned_to=%s"
        params.append(g.user["id"])
    value = "id::text || ':' || row_version" if key=="request_id" and action=="add_work_log" else "id"
    return [(r["value"],r["label"]) for r in rows(f"SELECT {value} AS value,{label} AS label FROM report.{view} WHERE {where} ORDER BY label,id", params)]


@bp.get("/list/<section>")
def listing(section):
    s = screen(section)
    filters, params, fields = [], [], {}
    search = request.args.get("q","").strip()
    if search:
        terms = [f"{k} ILIKE %s" for k in s.search.split()]
        if section=="addresses":
            terms += ["host(address) LIKE %s","network::text ILIKE %s"]
        filters.append("("+" OR ".join(terms)+")")
        params.extend(["%"+search+"%"]*len(s.search.split()))
        if section=="addresses":
            params.extend([search+"%","%"+search+"%"])
    for key, condition in FILTERS.get(section,{}).items():
        fields[key] = choices(key)
        if key=="lifecycle_status":
            fields[key].append(("retired","retired"))
        if request.args.get(key):
            filters.append(condition)
            params.append(request.args[key])
    where = " WHERE "+" AND ".join(filters) if filters else ""
    sort = request.args.get("sort", "id")
    if sort not in s.columns.split()+["id"]:
        sort = "id"
    page = get_page()
    data = rows(f"SELECT * FROM report.{s.view}{where} ORDER BY {sort} ASC,id LIMIT %s OFFSET %s", (*params,PAGE+1,(page-1)*PAGE))
    return render_template("list.html", title=s.title, section=section,s=s, fields=fields, data=data[:PAGE],page=page,more=len(data)>PAGE)


TABS = {
    "devices":{"interfaces":("v_interfaces","device_id=%s"),"connections":("v_active_connections","%s IN (device_a,device_b)"),
               "addresses":("v_ip_assignments","device_id=%s"),"requests":("v_request_list","device_id=%s"),
               "plans":("v_maintenance_schedule","device_id=%s"),"history":("v_device_history","device_id=%s")},
    "requests":{"works":("v_work","request_id=%s"),"history":("v_request_history","request_id=%s")}
}


@bp.get("/card/<section>/<int:ident>")
def card(section,ident):
    row = record(section,ident)
    tab = request.args.get("tab","main")
    data, columns = [], []
    page = get_page()
    if tab!="main":
        if tab not in TABS.get(section,{}):
            abort(404)
        view, condition = TABS[section][tab]
        data = rows(f"SELECT * FROM report.{view} WHERE {condition} ORDER BY id DESC LIMIT %s OFFSET %s",
                    (ident,PAGE+1,(page-1)*PAGE))
        columns = SCREENS[tab].columns.split() if tab in SCREENS else ["occurred_at","actor","entity_type","action","changes","comment"]
    if tab=="history":
        history_fields(data)
    interfaces = []
    if section=="devices" and tab in ("main","interfaces"):
        interfaces = rows("""SELECT i.*,c.id AS link_id,
            CASE WHEN c.port_a=i.id THEN c.endpoint_b ELSE c.endpoint_a END AS peer,
            CASE WHEN c.port_a=i.id THEN c.device_b ELSE c.device_a END AS peer_device
            FROM report.v_interfaces i LEFT JOIN report.v_active_connections c ON i.id IN (c.port_a,c.port_b)
            WHERE i.device_id=%s ORDER BY i.name,i.id""",(ident,))
    title = row.get("title") or row.get("name") or row.get("work_type") or row.get("port_name") or SCREENS[section].title
    related = references(row)
    details = set(LABELS).difference({"id","row_version","submission_key","device_a","device_b","endpoint_a","endpoint_b",
        "assignee","responsible","performer","manufacturer","device_type","location","model","subnet","assigned_to"})
    details.update(related)
    if section=="devices":
        details -= {"name","inventory_number","model_id","location_id","responsible_user_id","lifecycle_status","technical_condition"}
    elif section=="requests":
        details -= {"title","status","priority","description","resolution","due_at","assigned_to","device_id","inventory_number"}
    return render_template("card.html",related=related,detail_fields=details, title=title, section=section,row=row,s=SCREENS[section], tabs=TABS.get(section,{}),tab=tab,interfaces=interfaces,
                           data=data[:PAGE],columns=columns,page=page,more=len(data)>PAGE)


@bp.route("/action/<name>", defaults={"ident":None}, methods=["GET","POST"])
@bp.route("/action/<name>/<int:ident>", methods=["GET","POST"])
def action(name,ident):
    if name not in ACTIONS:
        abort(404)
    section = ACTION_SCREEN[name]
    if not allowed(name):
        abort(403)
    create = SCREENS[section].create==name
    if create != (ident is None):
        abort(404)
    row = record(section,ident) if ident is not None else {}
    if row and request.method=="GET" and not allowed(name,row):
        abort(403)
    fields = ACTIONS[name][1].split()
    if request.method=="POST":
        payload = {}
        for field in fields:
            key = field.rstrip("?")
            raw = request.form.get(key,"")
            value = raw if key=="password" else raw.strip()
            if not value and not field.endswith("?"):
                abort(400, "Заполните поле «"+LABELS[key]+"».")
            if value and key in ("planned_at","due_at"):
                try:
                    value = datetime.fromisoformat(value).replace(tzinfo=timezone()).isoformat()
                except ValueError:
                    abort(400, "Проверьте дату и время.")
            if key=="password":
                payload["password_hash"] = generate_password_hash(value)
            else:
                payload[key] = value or None
        payload["expected_version"] = request.form.get("expected_version") or None
        if name=="add_work_log":
            try:
                payload["request_id"],payload["expected_version"] = payload["request_id"].split(":")
            except ValueError:
                abort(400,"Перечитайте форму записи работы.")
        if name=="create_request":
            payload["submission_key"] = request.form.get("submission_key")
        if name=="connect_ports":
            for side in ("a","b"):
                if not rows("SELECT id FROM report.v_interfaces WHERE id=%s AND device_id=%s AND is_free",
                            (payload["port_"+side],request.form.get("device_"+side))):
                    return action_form(name,row,"Выбранный порт уже занят или недоступен. Выберите свободный порт."),409
        result = change(name,g.user["id"],payload,ident)
        flash("Изменения сохранены.")
        if name in ("disconnect_link","release_ip"):
            return redirect(url_for("web.listing",section=section))
        return redirect(url_for("web.card",section="requests" if name=="start_maintenance_task" else section,ident=result))
    return action_form(name,row)


def action_form(name,row,error=None):
    section = ACTION_SCREEN[name]
    fields = ACTIONS[name][1].split()
    submitted = request.form if request.method=="POST" else request.args
    available_ports = []
    selection = {}
    if name=="connect_ports":
        available_ports = rows("""SELECT i.id,i.name,i.device_id,d.inventory_number||' · '||d.name AS device
            FROM report.v_interfaces i JOIN report.v_device_inventory d ON d.id=i.device_id
            WHERE i.is_free ORDER BY d.inventory_number,i.name""")
        selection = {key:submitted.get(key,"") for key in ("device_a","port_a","device_b","port_b")}
        fields = [field for field in fields if field not in ("port_a","port_b")]
    controls = []
    for field in fields:
        key = field.rstrip("?")
        value = submitted.get(key,row.get(key,"")) if key!="password" else ""
        options = choices(key,name) if key in ENUMS or key in LOOKUPS else None
        if key=="request_id" and value and options and ":" not in str(value):
            value = next((v for v,_ in options if str(v).split(":")[0]==str(value)), "")
        if isinstance(value, bool):
            value = str(value).lower()
        if isinstance(value,datetime):
            value = value.astimezone(timezone()).strftime("%Y-%m-%dT%H:%M")
        controls.append((key,value if value is not None else "",options,not field.endswith("?")))
    return render_template("form.html",title=ACTIONS[name][0],section=section,row=row,controls=controls,submission=submitted.get("submission_key") or str(uuid4()),name=name,
                           expected=submitted.get("expected_version",row.get("row_version","")),error=error,
                           available_ports=available_ports,selection=selection)


@bp.get("/reports")
def reports():
    key = request.args.get("kind","inventory")
    if key not in REPORTS:
        abort(404)
    title, header, query = REPORTS[key]
    try:
        params = period(request.args) if key=="work" else ()
    except ValueError:
        abort(400,"Проверьте границы периода.")
    columns = header.split()
    page = get_page()
    if request.args.get("format")=="csv":
        output = io.StringIO(newline="")
        writer = csv.writer(output,delimiter=";")
        writer.writerow([LABELS[c] for c in columns])
        from flask import current_app
        display = current_app.jinja_env.filters["display"]
        for row in rows(query,params):
            values = [display(row[c]) for c in columns]
            writer.writerow(["'"+v if v.lstrip().startswith(("=","+","-","@")) or v.startswith(("\t","\r","\n")) else v for v in values])
        return Response("\ufeff"+output.getvalue(),mimetype="text/csv",headers={"Content-Disposition":f"attachment; filename=netinfra-{key}.csv"})
    data = rows(query+" LIMIT %s OFFSET %s",(*params,PAGE+1,(page-1)*PAGE))
    return render_template("reports.html",title="Отчёты",report_title=title,options=REPORTS,key=key,data=data[:PAGE],columns=columns,
                           page=page,more=len(data)>PAGE,start=params[0].date() if params else "",end=params[1].date() if params else "")
