import hashlib
import re
import time
from contextlib import closing, contextmanager

import psycopg
from flask import current_app, session
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from werkzeug.security import generate_password_hash


@contextmanager
def connect(config=None, *, token=None, serializable=False):
    if config is None:
        config = current_app.config["DATABASE"]
        token = session.get("db_token")
    with closing(psycopg.connect(**config, row_factory=dict_row)) as conn, conn:
        if serializable:
            conn.isolation_level = psycopg.IsolationLevel.SERIALIZABLE
        if token:
            conn.execute("SELECT api.bind_session(%s)", (str(token),))
        yield conn


def rows(query, params=(), *, config=None, token=None):
    with connect(config, token=token) as conn:
        return conn.execute(query, params).fetchall()


def new_password_hash(password):
    if not 10 <= len(password) <= 128 or not password.strip():
        raise ValueError("Пароль должен содержать от 10 до 128 символов и не может состоять из пробелов.")
    return generate_password_hash(password,method="scrypt:32768:8:1",salt_length=16)


def register_employee(login, person, password, confirmation, config):
    login, person = login.strip(), person.strip()
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{2,31}",login):
        raise ValueError("Логин должен содержать 3–32 знака. Начните с латинской буквы или цифры.")
    if not 2 <= len(person) <= 100 or not any(c.isalpha() for c in person) or not all(
            c.isalpha() or c in " .’'-" for c in person):
        raise ValueError("Введите имя длиной 2–100 знаков. Допустимы буквы, пробел, точка, дефис и апостроф.")
    if password != confirmation:
        raise ValueError("Введённые пароли не совпадают.")
    verifier = new_password_hash(password)
    try:
        with connect(config,serializable=True) as conn:
            return conn.execute("SELECT api.register_employee(%s,%s,%s) AS id",
                                (login,person,verifier)).fetchone()["id"]
    except psycopg.errors.UniqueViolation as exc:
        if exc.diag.constraint_name == "users_login":
            raise ValueError("Этот логин уже занят. Выберите другой.") from None
        raise


def sign_in(username, password, config):
    with connect(config) as conn:
        params = conn.execute("SELECT * FROM api.login_parameters(%s)", (username,)).fetchone()
        if not params:
            return None
        algorithm, *args = params["method"].split(":")
        salt = params["salt"].encode()
        if algorithm == "scrypt":
            n, r, p = map(int, args)
            verifier = hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, maxmem=132*n*r*p)
        elif algorithm == "pbkdf2":
            digest, iterations = args
            verifier = hashlib.pbkdf2_hmac(digest, password.encode(), salt, int(iterations))
        else:
            return None
        return conn.execute("SELECT api.sign_in(%s,%s) AS token", (username, verifier.hex())).fetchone()["token"]


def call(conn, name, actor, data, object_id=None):
    statement = sql.SQL("CALL api.{}(%s::bigint,%s::jsonb,%s::bigint)").format(sql.Identifier(name))
    row = conn.execute(statement, (actor, Jsonb(data), object_id)).fetchone()
    return row["object_id"] if isinstance(row, dict) else row[0]


def change(name, actor, data, object_id=None, *, config=None, token=None):
    for attempt in range(3):
        try:
            with connect(config, token=token, serializable=True) as conn:
                result = call(conn, name, actor, data, object_id)
            return result
        except (psycopg.errors.SerializationFailure, psycopg.errors.DeadlockDetected):
            if attempt == 2:
                raise
            time.sleep(0.025 * (attempt + 1))
