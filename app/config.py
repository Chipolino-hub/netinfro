import os
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
# The frozen client can use a local configuration next to its executable.
env_path = os.getenv("NETINFRA_ENV_FILE")
load_dotenv(Path(env_path) if env_path else ROOT / ".env")


def database_config(role="runtime", database=None):
    roles = {"runtime": ("netinfra_runtime", "RUNTIME_PASSWORD"),
             "migrator": ("netinfra_migrator", "MIGRATOR_PASSWORD"),
             "postgres": ("postgres", "POSTGRES_PASSWORD")}
    user, secret = roles[role]
    return dict(host="127.0.0.1", port=int(os.getenv("DB_PORT", "5432")),
                dbname=database or os.getenv("DB_NAME", "netinfra_dev"),
                user=user, password=os.environ[secret], connect_timeout=5,
                options="-c timezone=UTC -c client_encoding=UTF8")


def timezone():
    return ZoneInfo(os.getenv("APP_TIMEZONE", "Asia/Yekaterinburg"))
