import io
import secrets
from datetime import datetime
from uuid import uuid4

from flask import Blueprint, Response, abort, current_app, flash, g, redirect, render_template, request, session, url_for

from app.config import timezone
from app.queries.catalog import ACTIONS, ADMIN_SCREENS, CODES, ENUMS, LABELS, LOOKUPS, SCREENS, search_filter
from app.queries.details import RELATED, available_ports, device_ports, history_fields, references
from app.queries.reports import REPORTS, period
from app.services.database import change, rows, sign_in
from app.services.forms import action_data, field_options, work_requests
from app.services.permissions import ACTION_SCREEN, allowed_for
from app.services.presentation import write_csv

bp = Blueprint("web", __name__)
PAGE = 25


def allowed(name, row=None):
    return allowed_for(g.user, name, row)


@bp.route("/login", methods=["GET","POST"])
def login():
    if request.method=="POST":
        token = sign_in(request.form.get("username",""),request.form.get("password",""),current_app.config["DATABASE"])
        if token:
            if session.get("db_token"):
                rows("SELECT api.sign_out()")
            session.clear()
            session.update(db_token=str(token), csrf=secrets.token_urlsafe(32))
            identity = rows("SELECT role_code FROM api.session_user_info()")
            if not identity or identity[0]["role_code"]=="employee":
                rows("SELECT api.sign_out()")
                session.pop("db_token")
                flash("Для подачи и просмотра своих заявок откройте настольное приложение NetInfra."
                      if identity else "Сеанс завершён. Войдите снова.")
                return redirect(url_for("web.login"))
            return redirect(url_for("web.home"))
        flash("Проверьте логин и пароль.", "error")
    return render_template("login.html",title="Вход")


@bp.post("/logout")
def logout():
    rows("SELECT api.sign_out()")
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


def choices(key, action="", current=None):
    if key == "status":
        return [(code, CODES[code]) for code in ("new", "in_progress", "waiting", "closed", "cancelled")]
    if key in ("is_free", "overdue"):
        return [("true", "Да"), ("false", "Нет")]
    if key == "request_id" and action == "add_work_log":
        return [(f"{row['id']}:{row['row_version']}", f"№ {row['id']} · {row['title']}")
                for row in work_requests(g.user, rows)]
    return field_options(key, action, current, g.user, rows)


@bp.get("/list/<section>")
def listing(section):
    s = screen(section)
    filters, params, fields = [], [], {}
    search = request.args.get("q","").strip()
    if search:
        condition, params = search_filter(section, search)
        filters.append(condition)
    for key, condition in FILTERS.get(section,{}).items():
        fields[key] = choices(key)
        if key=="lifecycle_status":
            fields[key].append(("retired", CODES["retired"]))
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


@bp.get("/card/<section>/<int:ident>")
def card(section, ident):
    row = record(section, ident)
    tab = request.args.get("tab", "main")
    tabs = RELATED.get(section, {})
    if tab != "main" and tab not in tabs:
        abort(404)

    data, columns, interfaces = [], [], []
    page = get_page()
    if section == "devices" and tab in ("main", "interfaces"):
        interfaces = device_ports(ident)
    elif tab != "main":
        view, condition = tabs[tab]
        data = rows(f"SELECT * FROM report.{view} WHERE {condition} ORDER BY id DESC LIMIT %s OFFSET %s",
                    (ident, PAGE + 1, (page - 1) * PAGE))
        if tab == "history":
            history_fields(data)
            columns = ["occurred_at", "actor", "entity_type", "action", "changes", "comment"]
        else:
            columns = SCREENS[tab].columns.split()
    title = row.get("title") or row.get("name") or row.get("work_type") or row.get("port_name") or SCREENS[section].title
    related = references(row)
    details = set(LABELS).difference({"id","row_version","submission_key","device_a","device_b","endpoint_a","endpoint_b",
        "assignee","responsible","performer","manufacturer","device_type","location","model","subnet","assigned_to"})
    details.update(related)
    if section=="devices":
        details -= {"name","inventory_number","model_id","location_id","responsible_user_id","lifecycle_status","technical_condition"}
    elif section=="requests":
        details -= {"title","status","priority","description","resolution","due_at","assigned_to","device_id","inventory_number"}
    return render_template("card.html",related=related,detail_fields=details, title=title, section=section,row=row,s=SCREENS[section], tabs=tabs,tab=tab,interfaces=interfaces,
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
    # A repeated plan submission can return its existing ticket. PostgreSQL checks the row on POST.
    if row and request.method == "GET" and not allowed(name, row):
        abort(403)
    if request.method == "POST":
        try:
            payload = action_data(name, request.form)
        except ValueError as exc:
            return action_form(name, row, str(exc)), 400
        payload["expected_version"] = request.form.get("expected_version") or None
        if name=="add_work_log":
            try:
                payload["request_id"],payload["expected_version"] = payload["request_id"].split(":")
            except ValueError:
                return action_form(name, row, "Перечитайте форму записи работы."), 400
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
    ports = []
    selection = {}
    if name == "connect_ports":
        ports = available_ports()
        selection = {key:submitted.get(key,"") for key in ("device_a","port_a","device_b","port_b")}
        fields = [field for field in fields if field not in ("port_a","port_b")]
    controls = []
    for field in fields:
        key = field.rstrip("?")
        value = submitted.get(key,row.get(key,"")) if key!="password" else ""
        options = choices(key,name,row.get(key)) if key in ENUMS or key in LOOKUPS else None
        if key=="request_id" and value and options and ":" not in str(value):
            value = next((v for v,_ in options if str(v).split(":")[0]==str(value)), "")
        if isinstance(value, bool):
            value = str(value).lower()
        if isinstance(value,datetime):
            value = value.astimezone(timezone()).strftime("%Y-%m-%dT%H:%M")
        controls.append((key,value if value is not None else "",options,not field.endswith("?")))
    return render_template("form.html",title=ACTIONS[name][0],section=section,row=row,controls=controls,submission=submitted.get("submission_key") or str(uuid4()),name=name,
                           expected=submitted.get("expected_version",row.get("row_version","")),error=error,
                           available_ports=ports, selection=selection)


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
        write_csv(output, columns, rows(query, params))
        return Response("\ufeff"+output.getvalue(),mimetype="text/csv",headers={"Content-Disposition":f"attachment; filename=netinfra-{key}.csv"})
    data = rows(query+" LIMIT %s OFFSET %s",(*params,PAGE+1,(page-1)*PAGE))
    return render_template("reports.html",title="Отчёты",report_title=title,options=REPORTS,key=key,data=data[:PAGE],columns=columns,
                           page=page,more=len(data)>PAGE,start=params[0].date() if params else "",end=params[1].date() if params else "")
