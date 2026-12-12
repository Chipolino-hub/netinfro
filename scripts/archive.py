"""Stream pg_dump/pg_restore in binary mode. Each restore gets a fresh database."""
import argparse
from datetime import datetime, timezone
from pathlib import Path
import subprocess
from uuid import uuid4

import psycopg
from psycopg import sql

from app.config import ROOT, database_config
from scripts.manage import DATABASES


def backup(docker, database):
    if database not in DATABASES:
        raise ValueError("Недопустимая база")
    folder = ROOT / "backups"
    folder.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = folder / f"{database}-{stamp}-{uuid4().hex[:8]}.dump"
    temp = path.with_suffix(".partial")
    try:
        with temp.open("xb") as stream:
            subprocess.run([docker,"compose","exec","-T","db","pg_dump","-U","postgres","-Fc",
                            "--exclude-table-data=core.login_sessions",database],
                           cwd=ROOT, stdout=stream,check=True)
        temp.rename(path)
    finally:
        temp.unlink(missing_ok=True)
    return path


def verify_restore(target):
    with psycopg.connect(**database_config("runtime", target)) as conn:
        conn.execute("SELECT id FROM report.v_device_inventory LIMIT 1")
        grants = conn.execute("""
            SELECT has_function_privilege(current_user, 'api.register_device(bigint,jsonb,bigint)', 'execute'),
                   has_table_privilege(current_user, c.oid, 'insert')
            FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname='core' AND c.relname='devices'
        """).fetchone()
        if grants != (True, False):
            raise RuntimeError("Проверка прав восстановленной базы не прошла")
    with psycopg.connect(**database_config("migrator", target)) as conn:
        conn.execute("SET LOCAL ROLE netinfra_owner")
        return conn.execute("""
            SELECT (SELECT count(*) FROM report.v_device_inventory), (SELECT count(*) FROM report.v_history)
        """).fetchone()


def restore(docker, path):
    target = "netinfra_restore_" + uuid4().hex[:12]
    database = sql.Identifier(target)
    with Path(path).open("rb") as stream, psycopg.connect(**database_config("postgres", "postgres"), autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {} OWNER netinfra_owner TEMPLATE template0").format(database))
        try:
            conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(database))
            subprocess.run(
                [docker, "compose", "exec", "-T", "db", "pg_restore", "--single-transaction",
                 "--exit-on-error", "-U", "postgres", "-d", target],
                cwd=ROOT, stdin=stream, check=True,
            )
            conn.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO netinfra_runtime,netinfra_migrator").format(database))
            return target, verify_restore(target)
        except (Exception, KeyboardInterrupt) as error:
            # CREATE DATABASE is outside the try so a name collision cannot drop an existing database.
            try:
                conn.execute(sql.SQL("DROP DATABASE {}").format(database))
            except psycopg.Error as cleanup_error:
                error.add_note(f"Не удалось удалить незавершённую копию {target}: {cleanup_error}")
            raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("backup","restore"))
    parser.add_argument("source")
    parser.add_argument("--docker",default="docker")
    args = parser.parse_args()
    print(backup(args.docker,args.source) if args.command=="backup" else restore(args.docker,args.source))
