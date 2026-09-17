"""
setup_db.py — One-time script to provision the Postgres schema (Neon/Supabase)
and load train.csv into it. Safe to re-run (idempotent): drops and recreates
the `sales` table each time; `users` is only seeded if empty.

Requires DATABASE_URL to be set in backend/.env before running.
"""

from pathlib import Path

import pandas as pd
from dotenv import load_dotenv
from sqlalchemy import text

load_dotenv()

from db import get_engine  # noqa: E402  (must load .env first)
from auth import pwd_context  # noqa: E402

CSV_PATH = Path(__file__).parent.parent / "train.csv"

DEMO_USERS = [
    {"username": "admin", "password": "password123", "role": "admin"},
    {"username": "viewer", "password": "viewer123", "role": "viewer"},
]


def _load_sales(engine) -> None:
    if not CSV_PATH.exists():
        raise FileNotFoundError(f"train.csv not found at {CSV_PATH}")

    print(f"Reading {CSV_PATH} ...")
    df = pd.read_csv(CSV_PATH)

    # Normalize column names: strip spaces, lowercase, replace spaces with underscores
    df.columns = [c.strip().lower().replace(" ", "_").replace("-", "_") for c in df.columns]

    # Parse dates — DD/MM/YYYY format in the source CSV
    for date_col in ["order_date", "ship_date"]:
        if date_col in df.columns:
            df[date_col] = pd.to_datetime(df[date_col], dayfirst=True, errors="coerce").dt.date

    # Drop rows where sales is null
    df = df.dropna(subset=["sales"])
    df["sales"] = pd.to_numeric(df["sales"], errors="coerce").fillna(0.0)

    print(f"Loaded {len(df)} rows. Writing to Postgres ...")

    with engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS sales"))

    df.to_sql("sales", engine, if_exists="replace", index=False)

    with engine.begin() as conn:
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_order_date ON sales(order_date)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_region ON sales(region)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_category ON sales(category)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_segment ON sales(segment)"))

    print("Sales table created.")


def _setup_users(engine) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id SERIAL PRIMARY KEY,
                    username TEXT UNIQUE NOT NULL,
                    hashed_password TEXT NOT NULL,
                    role TEXT NOT NULL
                )
                """
            )
        )
        existing = conn.execute(text("SELECT COUNT(*) FROM users")).scalar()
        if existing == 0:
            for u in DEMO_USERS:
                conn.execute(
                    text(
                        "INSERT INTO users (username, hashed_password, role) "
                        "VALUES (:username, :hashed_password, :role)"
                    ),
                    {
                        "username": u["username"],
                        "hashed_password": pwd_context.hash(u["password"]),
                        "role": u["role"],
                    },
                )
            print(f"Seeded {len(DEMO_USERS)} demo users (admin/password123, viewer/viewer123).")
        else:
            print(f"users table already has {existing} row(s), skipping seed.")


def _setup_chat_tables(engine) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS chat_turns (
                    id SERIAL PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    question TEXT NOT NULL,
                    sql_query TEXT,
                    answer TEXT,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
                )
                """
            )
        )
        conn.execute(
            text("CREATE INDEX IF NOT EXISTS idx_chat_turns_session ON chat_turns(session_id, id)")
        )
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS user_chat_state (
                    username TEXT PRIMARY KEY,
                    session_id TEXT,
                    messages JSONB NOT NULL DEFAULT '[]',
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
                )
                """
            )
        )
    print("Chat tables ready.")


def setup():
    engine = get_engine()
    _load_sales(engine)
    _setup_users(engine)
    _setup_chat_tables(engine)
    print("\n✅ Database ready.")


if __name__ == "__main__":
    setup()
