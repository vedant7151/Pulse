"""
db.py — PostgreSQL connection (Neon / Supabase, free tier).

Replaces the old local SQLite file. Reads DATABASE_URL from the environment
and hands out a shared, connection-pooled SQLAlchemy engine.
"""

import os
from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine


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
    # Neon/Supabase both sit behind a pooler; keep our own pool small since
    # the free tiers cap total concurrent connections.
    return create_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=5)
