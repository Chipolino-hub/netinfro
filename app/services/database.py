import time
from contextlib import closing, contextmanager

import psycopg
from flask import current_app
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


@contextmanager
def connect(config=None):
    if config is None:
        config = current_app.config["DATABASE"]
    with closing(psycopg.connect(**config, row_factory=dict_row)) as conn, conn:
        yield conn


def rows(query, params=(), *, config=None):
    with connect(config) as conn:
        return conn.execute(query, params).fetchall()


def call(conn, name, actor, data, object_id=None):
    statement = sql.SQL("CALL api.{}(%s::bigint,%s::jsonb,%s::bigint)").format(sql.Identifier(name))
    row = conn.execute(statement, (actor, Jsonb(data), object_id)).fetchone()
    return row["object_id"] if isinstance(row, dict) else row[0]


def change(name, actor, data, object_id=None, *, config=None):
    for attempt in range(3):
        try:
            with connect(config) as conn:
                conn.isolation_level = psycopg.IsolationLevel.SERIALIZABLE
                result = call(conn, name, actor, data, object_id)
            return result
        except (psycopg.errors.SerializationFailure, psycopg.errors.DeadlockDetected):
            if attempt == 2:
                raise
            time.sleep(0.025 * (attempt + 1))
