"""
db.py — PostgreSQL (Neon) connection pool + read-only analytics query helper.

Provides:
  - get_engine()           : main read/write SQLAlchemy engine (DATABASE_URL)
  - get_readonly_engine()  : restricted engine (READONLY_DATABASE_URL if set,
                             else falls back to get_engine() inside a READ ONLY tx)
  - run_readonly_sql()     : executes validated analytics SQL with READ ONLY mode,
                             5-second statement_timeout, and auto LIMIT cap.
"""

from __future__ import annotations

import os
import re
from functools import lru_cache
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

READONLY_TIMEOUT_MS = int(os.getenv("READONLY_STATEMENT_TIMEOUT_MS", "5000"))


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    url = os.getenv("DATABASE_URL")
    if not url:
        raise RuntimeError(
            "DATABASE_URL is not set. Create a free Postgres database at "
            "https://neon.tech or https://supabase.com, then put its connection "
            "string in backend/.env as:\n"
            "  DATABASE_URL=postgresql://user:password@host/dbname?sslmode=require"
        )
    # Neon sits behind a pooler; keep pool modest for free-tier connection caps.
    return create_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=5)


@lru_cache(maxsize=1)
def get_readonly_engine() -> Engine:
    ro_url = os.getenv("READONLY_DATABASE_URL")
    if ro_url:
        return create_engine(ro_url, pool_pre_ping=True, pool_size=3, max_overflow=3)
    return get_engine()


def is_dedicated_readonly_role_configured() -> bool:
    return bool(os.getenv("READONLY_DATABASE_URL"))


def run_readonly_sql(sql: str, limit: int = 200, timeout_ms: int = READONLY_TIMEOUT_MS) -> list[dict[str, Any]]:
    """
    Execute a read-only SELECT inside an explicit READ ONLY transaction with
    a PostgreSQL `statement_timeout`, injecting LIMIT if absent.
    """
    stripped = sql.strip().rstrip(";")
    if not re.search(r"\bLIMIT\b", stripped, re.IGNORECASE):
        stripped = f"{stripped} LIMIT {limit}"

    engine = get_readonly_engine()
    with engine.connect() as conn:
        trans = conn.begin()
        try:
            conn.execute(text("SET TRANSACTION READ ONLY"))
            conn.execute(text(f"SET LOCAL statement_timeout = {int(timeout_ms)}"))
            # exec_driver_sql avoids SQLAlchemy interpreting Postgres `::type` casts as bind params
            rows = conn.exec_driver_sql(stripped).mappings().all()
            trans.commit()
            return [dict(r) for r in rows]
        except Exception:
            trans.rollback()
            raise
