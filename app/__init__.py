import hmac
import os
import secrets
from datetime import datetime
from flask import Flask, abort, g, redirect, render_template, request, session, url_for
import psycopg

from .config import database_config, timezone
from .queries.catalog import ACTIONS, ADMIN, CODES, LABELS, NETWORK, SCREENS
from .services.database import rows


def create_app(config=None):
    app = Flask(__name__)
    app.config.from_mapping(SECRET_KEY=os.environ["SESSION_SECRET"], DATABASE=database_config(),
                            SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                            SESSION_COOKIE_SECURE=os.getenv("COOKIE_SECURE")=="1", MAX_CONTENT_LENGTH=512*1024)
    app.config.update(config or {})
    from .routes.web import bp, allowed, action_form, record, ACTION_SCREEN
    app.register_blueprint(bp)

    @app.before_request
    def session_user():
        g.user = None
        if request.endpoint == "static":
            return
        if request.method == "POST":
            token = session.get("csrf", "")
            if not token or not hmac.compare_digest(token.encode(), request.form.get("csrf", "").encode()):
                abort(400, "Срок действия формы истёк. Обновите страницу.")
        session.setdefault("csrf", secrets.token_urlsafe(32))
        if session.get("db_token"):
            result = rows("SELECT * FROM api.session_user_info()")
            if result:
                g.user = result[0]
            else:
                session.pop("db_token", None)
        if not g.user and request.endpoint != "web.login":
            return redirect(url_for("web.login"))

    @app.template_filter("display")
    def display(value):
        if value is None or value == "":
            return "—"
        if isinstance(value, bool):
            return "Да" if value else "Нет"
        if isinstance(value, datetime):
            return value.astimezone(timezone()).strftime("%d.%m.%Y %H:%M")
        return CODES.get(str(value), str(value))

    def page_url(number):
        params = {**request.args.to_dict(), **request.view_args, "page": number}
        return url_for(request.endpoint, **params)

    app.jinja_env.globals.update(screens=SCREENS, labels=LABELS, actions=ACTIONS, allowed=allowed, network=NETWORK, admin=ADMIN, page_url=page_url)
    @app.errorhandler(psycopg.Error)
    def database_error(exc):
        state = exc.sqlstate or ""
        if state=="28000" and session.get("db_token"):
            session.clear()
            return redirect(url_for("web.login"))
        messages = {"23505":"Такая запись уже существует или ресурс занят.", "23P01":"Действующие подсети пересекаются.",
                    "23503":"Связанная запись отсутствует или ещё используется.", "23514":"Проверьте допустимые значения полей.",
                    "23502":"Заполните обязательные поля.", "P0002":"Запись не найдена.", "42501":"Недостаточно прав.",
                    "40001":"Данные изменились. Обновите страницу и повторите действие.", "40P01":"Обновите страницу и повторите действие."}
        message = exc.diag.message_primary if state=="P0001" else messages.get(state)
        if state.startswith("22"):
            message = "Проверьте формат введённых данных."
        status = 403 if state=="42501" else 409 if message else 503
        if not message:
            app.logger.error("Ошибка PostgreSQL, SQLSTATE %s", state or "соединение")
        if request.endpoint=="web.action" and request.method=="POST" and status==409:
            name=request.view_args["name"]
            ident=request.view_args.get("ident")
            if name=="connect_ports" and state=="23505":
                message="Порт уже занят. Список свободных портов обновлён."
            return action_form(name,record(ACTION_SCREEN[name],ident) if ident else {},message),status
        return render_template("error.html", title="Операция не выполнена", message=message or "Ошибка обращения к базе данных."), status

    from werkzeug.exceptions import HTTPException
    @app.errorhandler(HTTPException)
    def http_error(exc):
        message = exc.description if not exc.description.isascii() else {403:"Недостаточно прав.",404:"Страница не найдена."}.get(exc.code,"Некорректный запрос.")
        if exc.code==400 and request.endpoint=="web.action" and g.user and request.form.get("csrf")==session.get("csrf"):
            name=request.view_args["name"]
            ident=request.view_args.get("ident")
            if name in ACTION_SCREEN and allowed(name):
                return action_form(name,record(ACTION_SCREEN[name],ident) if ident else {},message),400
        return render_template("error.html", title="Операция не выполнена", message=message), exc.code
    return app
