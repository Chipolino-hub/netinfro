"""Generate local credentials once, retaining every existing setting."""
import secrets
from pathlib import Path
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
example = dotenv_values(ROOT / ".env.example")
path = ROOT / ".env"
if not path.exists():
    with path.open("x", encoding="utf-8") as stream:
        for key, value in example.items():
            stream.write(f"{key}={value or secrets.token_urlsafe(32)}\n")
