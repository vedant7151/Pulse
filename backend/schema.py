"""
schema.py — PostgreSQL (Neon) schema provisioning for Pulse Crypto Market Intelligence.

Drops the legacy `sales` table (Superstore CSV) and creates the rollup-based
time-series schema:
  - assets
  - candles_1m, candles_1h, candles_1d
  - anomalies
  - forecasts
  - stream_health

Preserves `users`, `chat_turns`, and `user_chat_state` (creating them if absent).
Safe to re-run (idempotent).
"""

from sqlalchemy import text
from sqlalchemy.engine import Engine

from assets_config import ASSETS
from auth import pwd_context

DEMO_USERS = [
    {"username": "admin", "password": "password123", "role": "admin"},
    {"username": "viewer", "password": "viewer123", "role": "viewer"},
]

CANDLE_TABLES = ("candles_1m", "candles_1h", "candles_1d")


def drop_legacy_sales(engine: Engine) -> None:
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS sales CASCADE"))
    print("Dropped legacy `sales` table (if it existed).")


def create_market_schema(engine: Engine) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS assets (
                    symbol           TEXT PRIMARY KEY,
                    name             TEXT NOT NULL,
                    base_currency    TEXT NOT NULL,
                    quote_currency   TEXT NOT NULL DEFAULT 'USD',
                    category         TEXT NOT NULL,
                    coinbase_id      TEXT NOT NULL,
                    kraken_rest_pair TEXT NOT NULL,
                    kraken_ws_symbol TEXT NOT NULL,
                    is_active        BOOLEAN NOT NULL DEFAULT TRUE,
                    created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
                )
                """
            )
        )

        for table in CANDLE_TABLES:
            conn.execute(
                text(
                    f"""
                    CREATE TABLE IF NOT EXISTS {table} (
                        symbol       TEXT NOT NULL REFERENCES assets(symbol) ON DELETE CASCADE,
                        exchange     TEXT NOT NULL,
                        bucket_ts    TIMESTAMPTZ NOT NULL,
                        open         DOUBLE PRECISION NOT NULL,
                        high         DOUBLE PRECISION NOT NULL,
                        low          DOUBLE PRECISION NOT NULL,
                        close        DOUBLE PRECISION NOT NULL,
                        volume       DOUBLE PRECISION NOT NULL DEFAULT 0,
                        quote_volume DOUBLE PRECISION NOT NULL DEFAULT 0,
                        trade_count  INTEGER NOT NULL DEFAULT 0,
                        spread_avg   DOUBLE PRECISION,
                        PRIMARY KEY (symbol, exchange, bucket_ts)
                    )
                    """
                )
            )
            conn.execute(
                text(
                    f"CREATE INDEX IF NOT EXISTS idx_{table}_bucket ON {table}(bucket_ts DESC)"
                )
            )
            conn.execute(
                text(
                    f"CREATE INDEX IF NOT EXISTS idx_{table}_sym_bucket "
                    f"ON {table}(symbol, bucket_ts DESC)"
                )
            )

        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS anomalies (
                    id             SERIAL PRIMARY KEY,
                    symbol         TEXT NOT NULL REFERENCES assets(symbol) ON DELETE CASCADE,
                    exchange       TEXT NOT NULL,
                    timeframe      TEXT NOT NULL,
                    bucket_ts      TIMESTAMPTZ NOT NULL,
                    metric         TEXT NOT NULL,
                    actual_value   DOUBLE PRECISION NOT NULL,
                    expected_value DOUBLE PRECISION NOT NULL,
                    z_score        DOUBLE PRECISION NOT NULL,
                    direction      TEXT NOT NULL,
                    deviation_pct  DOUBLE PRECISION NOT NULL DEFAULT 0,
                    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
                    UNIQUE (symbol, exchange, timeframe, bucket_ts, metric)
                )
                """
            )
        )
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS idx_anomalies_ts ON anomalies(bucket_ts DESC)"
            )
        )
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS idx_anomalies_sym_ts ON anomalies(symbol, bucket_ts DESC)"
            )
        )

        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS forecasts (
                    id              SERIAL PRIMARY KEY,
                    run_at          TIMESTAMPTZ NOT NULL,
                    symbol          TEXT NOT NULL REFERENCES assets(symbol) ON DELETE CASCADE,
                    timeframe       TEXT NOT NULL,
                    horizon_periods INTEGER NOT NULL,
                    target_ts       TIMESTAMPTZ NOT NULL,
                    yhat            DOUBLE PRECISION NOT NULL,
                    yhat_lower      DOUBLE PRECISION NOT NULL,
                    yhat_upper      DOUBLE PRECISION NOT NULL,
                    UNIQUE (symbol, timeframe, target_ts, run_at)
                )
                """
            )
        )
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS idx_forecasts_lookup "
                "ON forecasts(symbol, timeframe, run_at DESC, target_ts)"
            )
        )

        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS stream_health (
                    exchange      TEXT PRIMARY KEY,
                    last_tick_at  TIMESTAMPTZ,
                    ticks_per_min DOUBLE PRECISION NOT NULL DEFAULT 0,
                    status        TEXT NOT NULL DEFAULT 'idle',
                    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
                )
                """
            )
        )
    print("Market schema ready (assets, candles_1m, candles_1h, candles_1d, anomalies, forecasts, stream_health).")


def ensure_auth_and_chat_tables(engine: Engine) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id              SERIAL PRIMARY KEY,
                    username        TEXT UNIQUE NOT NULL,
                    hashed_password TEXT NOT NULL,
                    role            TEXT NOT NULL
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
            print("Seeded demo users.")

        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS chat_turns (
                    id         SERIAL PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    question   TEXT NOT NULL,
                    sql_query  TEXT,
                    answer     TEXT,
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
                    username   TEXT PRIMARY KEY,
                    session_id TEXT,
                    messages   JSONB NOT NULL DEFAULT '[]',
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
                )
                """
            )
        )
    print("Auth & chat tables verified.")


def seed_assets(engine: Engine) -> None:
    upsert_sql = text(
        """
        INSERT INTO assets (
            symbol, name, base_currency, quote_currency, category,
            coinbase_id, kraken_rest_pair, kraken_ws_symbol, is_active
        )
        VALUES (
            :symbol, :name, :base_currency, :quote_currency, :category,
            :coinbase_id, :kraken_rest_pair, :kraken_ws_symbol, TRUE
        )
        ON CONFLICT (symbol) DO UPDATE SET
            name             = EXCLUDED.name,
            base_currency    = EXCLUDED.base_currency,
            quote_currency   = EXCLUDED.quote_currency,
            category         = EXCLUDED.category,
            coinbase_id      = EXCLUDED.coinbase_id,
            kraken_rest_pair = EXCLUDED.kraken_rest_pair,
            kraken_ws_symbol = EXCLUDED.kraken_ws_symbol,
            is_active        = TRUE
        """
    )
    with engine.begin() as conn:
        conn.execute(upsert_sql, ASSETS)
    print(f"Seeded/updated {len(ASSETS)} assets across {len({a['category'] for a in ASSETS})} categories.")
