"""
setup_readonly_role.py — Provision the restricted `pulse_readonly` Postgres role in Neon.

Grants SELECT ONLY on the public analytics tables:
  assets, candles_1m, candles_1h, candles_1d, anomalies, forecasts, stream_health

Explicitly revokes/omits access to:
  users, chat_turns, user_chat_state

Updates backend/.env with READONLY_DATABASE_URL (never prints credentials).
Safe to re-run (rotates password & re-applies grants).

Usage:
    cd backend
    python setup_readonly_role.py
"""

from __future__ import annotations

import os
import secrets
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from dotenv import load_dotenv
from sqlalchemy import text

load_dotenv()

from db import get_engine  # noqa: E402
from sql_guard import ALLOWED_TABLES  # noqa: E402

ROLE_NAME = "pulse_readonly"
ENV_PATH = Path(__file__).parent / ".env"


def _build_readonly_url(base_url: str, username: str, password: str) -> str:
    parts = urlsplit(base_url)
    host_part = parts.hostname or ""
    if parts.port:
        host_part = f"{host_part}:{parts.port}"
    netloc = f"{username}:{password}@{host_part}"
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


def _update_env_var(key: str, value: str) -> None:
    lines = ENV_PATH.read_text(encoding="utf-8").splitlines() if ENV_PATH.exists() else []
    replaced = False
    new_lines = []
    for line in lines:
        if line.startswith(f"{key}="):
            new_lines.append(f"{key}={value}")
            replaced = True
        else:
            new_lines.append(line)
    if not replaced:
        if new_lines and new_lines[-1] != "":
            new_lines.append("")
        new_lines.append(f"{key}={value}")
    ENV_PATH.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


def main() -> None:
    base_url = os.getenv("DATABASE_URL")
    if not base_url:
        raise RuntimeError("DATABASE_URL is not set in backend/.env")

    password = secrets.token_hex(24)
    engine = get_engine()
    table_list = ", ".join(sorted(ALLOWED_TABLES))

    with engine.begin() as conn:
        exists = conn.execute(
            text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": ROLE_NAME}
        ).scalar()
        if exists:
            conn.execute(text(f"ALTER ROLE {ROLE_NAME} WITH LOGIN PASSWORD '{password}'"))
            print(f"Updated password for existing role `{ROLE_NAME}`.")
        else:
            conn.execute(text(f"CREATE ROLE {ROLE_NAME} WITH LOGIN PASSWORD '{password}'"))
            print(f"Created role `{ROLE_NAME}`.")

        conn.execute(text(f"ALTER ROLE {ROLE_NAME} SET default_transaction_read_only = on"))
        conn.execute(text(f"ALTER ROLE {ROLE_NAME} SET statement_timeout = '5s'"))
        conn.execute(text(f"GRANT USAGE ON SCHEMA public TO {ROLE_NAME}"))
        conn.execute(text(f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {ROLE_NAME}"))
        conn.execute(text(f"GRANT SELECT ON TABLE {table_list} TO {ROLE_NAME}"))

    ro_url = _build_readonly_url(base_url, ROLE_NAME, password)
    _update_env_var("READONLY_DATABASE_URL", ro_url)
    print(f"Granted SELECT on: {table_list}")
    print("Saved READONLY_DATABASE_URL to backend/.env (credentials not printed).")


if __name__ == "__main__":
    main()
