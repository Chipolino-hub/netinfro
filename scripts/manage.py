import argparse
import hashlib
import os
import secrets

import psycopg
from psycopg import sql
from app.config import ROOT, database_config
from app.services.database import new_password_hash
from db.seeds.demo import seed

DATABASES = ("netinfra_dev", "netinfra_test", "netinfra_demo")


def bootstrap(database):
    if database not in DATABASES:
        raise ValueError("Недопустимое имя базы проекта")
    with psycopg.connect(**database_config("postgres", "postgres"), autocommit=True) as conn:
        conn.execute("SELECT pg_advisory_lock(381441709)")
        for name, password_key in (("netinfra_owner", None), ("netinfra_migrator", "MIGRATOR_PASSWORD"),
                                   ("netinfra_runtime", "RUNTIME_PASSWORD")):
            if conn.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (name,)).fetchone():
                continue
            options = sql.SQL("NOLOGIN") if not password_key else sql.SQL("LOGIN PASSWORD {}").format(sql.Literal(os.environ[password_key]))
            conn.execute(sql.SQL("CREATE ROLE {} {}").format(sql.Identifier(name), options))
        conn.execute("GRANT netinfra_owner TO netinfra_migrator")
        conn.execute('GRANT SET ON PARAMETER "netinfra.demo_login" TO netinfra_owner')
        if not conn.execute("SELECT 1 FROM pg_database WHERE datname=%s", (database,)).fetchone():
            conn.execute(sql.SQL("CREATE DATABASE {} OWNER netinfra_owner").format(sql.Identifier(database)))
        conn.execute(sql.SQL("ALTER DATABASE {} OWNER TO netinfra_owner").format(sql.Identifier(database)))
        conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(database)))
        conn.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO netinfra_runtime,netinfra_migrator").format(sql.Identifier(database)))


def prepare(database):
    bootstrap(database)
    with psycopg.connect(**database_config("migrator", database)) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL SERIALIZABLE")
        conn.execute("SET LOCAL ROLE netinfra_owner")
        conn.execute("SELECT pg_advisory_xact_lock(381441710)")
        conn.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        conn.execute("CREATE SCHEMA IF NOT EXISTS meta")
        conn.execute("CREATE TABLE IF NOT EXISTS meta.migrations(name text PRIMARY KEY, digest text NOT NULL)")
        for path in sorted((ROOT / "db/migrations").glob("*.sql")):
            source = path.read_text(encoding="utf-8")
            digest = hashlib.sha256(source.encode()).hexdigest()
            row = conn.execute("SELECT digest FROM meta.migrations WHERE name=%s", (path.name,)).fetchone()
            if row:
                if row[0] != digest:
                    raise ValueError(f"Изменилась применённая миграция {path.name}")
                continue
            conn.execute(source)
            conn.execute("INSERT INTO meta.migrations VALUES (%s,%s)", (path.name, digest))
        conn.execute("CREATE TABLE IF NOT EXISTS meta.seed_versions(name text PRIMARY KEY)")
        if not conn.execute("SELECT 1 FROM meta.seed_versions WHERE name='demo-v1'").fetchone():
            seed(conn)
            conn.execute("INSERT INTO meta.seed_versions VALUES ('demo-v1')")
        if database in ("netinfra_demo","netinfra_test") and not conn.execute(
                "SELECT 1 FROM meta.seed_versions WHERE name='demo-employee-v1'").fetchone():
            if not conn.execute("SELECT 1 FROM core.app_users WHERE lower(btrim(username))='demo_employee'").fetchone():
                conn.execute("SELECT api.register_employee(%s,%s,%s)",("demo_employee","Демонстрационный сотрудник",
                             new_password_hash(secrets.token_urlsafe(32))))
            conn.execute("INSERT INTO meta.seed_versions VALUES ('demo-employee-v1')")
        print(database, conn.execute("SHOW server_version").fetchone()[0])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["prepare"])
    parser.add_argument("database", choices=DATABASES)
    args = parser.parse_args()
    prepare(args.database)
