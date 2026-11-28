import hashlib
import time
from contextlib import closing, contextmanager

import psycopg
from flask import current_app, session
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


@contextmanager
def connect(config=None, *, token=None, serializable=False):
    if config is None:
        config = current_app.config["DATABASE"]
        token = session.get("db_token")
    with closing(psycopg.connect(**config, row_factory=dict_row)) as conn, conn:
        if serializable:
            conn.isolation_level = psycopg.IsolationLevel.SERIALIZABLE
        if token:
            conn.execute("SELECT set_config('netinfra.session_token',%s,true)", (str(token),))
        yield conn


def rows(query, params=(), *, config=None, token=None):
    with connect(config, token=token) as conn:
        return conn.execute(query, params).fetchall()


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
