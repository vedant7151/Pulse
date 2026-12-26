"""
backfill_crypto.py — Phase 1 one-time (idempotent) bootstrap script:
  1. Drops legacy `sales` table
  2. Provisions the new Neon Postgres crypto rollup schema
  3. Seeds all 30 curated assets (8 sectors)
  4. Backfills historical candles from Coinbase Exchange & Kraken public REST APIs:
       - candles_1d: up to 300 days (Coinbase) & up to 720 days (Kraken)
       - candles_1h: 720 hours / 30 days (Coinbase paginated + Kraken single call)
       - candles_1m: last 120 minutes / 2 hours (Coinbase + Kraken)
  5. Computes initial Z-score anomalies on 1h & 1d candles (return & volume spikes)

Zero API keys required. Safe to re-run (uses ON CONFLICT DO UPDATE).

Usage:
    cd backend
    python backfill_crypto.py
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
from dotenv import load_dotenv
from psycopg2.extras import execute_values
from sqlalchemy import text

load_dotenv()

from assets_config import ASSETS  # noqa: E402
from db import get_engine  # noqa: E402
from schema import (  # noqa: E402
    create_market_schema,
    drop_legacy_sales,
    ensure_auth_and_chat_tables,
    seed_assets,
)

COINBASE_BASE = "https://api.exchange.coinbase.com"
KRAKEN_BASE = "https://api.kraken.com/0/public"
HEADERS = {"User-Agent": "PulseCryptoDashboard/1.0", "Accept": "application/json"}

# Polite spacing between requests to respect public rate limits
CB_SLEEP_SEC = 0.14
KR_SLEEP_SEC = 0.25


def _get_json(url: str, retries: int = 3, backoff: float = 1.0):
    last_err = None
    for attempt in range(retries):
        req = urllib.request.Request(url, headers=HEADERS)
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            last_err = e
            if e.code in (429, 500, 502, 503, 504):
                time.sleep(backoff * (2 ** attempt))
                continue
            raise
        except Exception as e:
            last_err = e
            time.sleep(backoff * (2 ** attempt))
    raise RuntimeError(f"GET failed after {retries} attempts: {url} ({last_err})")


def _fetch_coinbase_candles(
    product_id: str,
    granularity: int,
    start: datetime,
    end: datetime,
    max_per_call: int = 300,
) -> list[tuple]:
    """
    Fetch Coinbase candles in ascending UTC order, paginated backward from `end`.
    Returns tuples ready for upsert:
      (symbol, exchange, bucket_ts, open, high, low, close, volume, quote_volume, trade_count, spread_avg)
    """
    rows_by_ts: dict[int, tuple] = {}
    window = timedelta(seconds=granularity * max_per_call)
    cur_end = end

    while cur_end > start:
        cur_start = max(start, cur_end - window)
        params = urllib.parse.urlencode(
            {
                "granularity": granularity,
                "start": cur_start.isoformat().replace("+00:00", "Z"),
                "end": cur_end.isoformat().replace("+00:00", "Z"),
            }
        )
        url = f"{COINBASE_BASE}/products/{product_id}/candles?{params}"
        try:
            data = _get_json(url)
        except Exception as e:
            print(f"    [WARN] Coinbase {product_id} g={granularity} failed: {e}")
            break

        if not isinstance(data, list):
            break

        for c in data:
            # Coinbase format: [time, low, high, open, close, volume]
            ts_sec, low, high, open_, close, vol = c
            ts_sec = int(ts_sec)
            close_f = float(close)
            vol_f = float(vol)
            rows_by_ts[ts_sec] = (
                product_id,
                "coinbase",
                datetime.fromtimestamp(ts_sec, tz=timezone.utc),
                float(open_),
                float(high),
                float(low),
                close_f,
                vol_f,
                close_f * vol_f,
                0,
                None,
            )

        cur_end = cur_start
        time.sleep(CB_SLEEP_SEC)

    return [rows_by_ts[k] for k in sorted(rows_by_ts)]


def _fetch_kraken_ohlc(
    symbol: str,
    kraken_pair: str,
    interval_min: int,
    since_ts: int | None = None,
    limit_recent: int | None = None,
) -> list[tuple]:
    """
    Fetch Kraken OHLC (returns up to 720 candles per call).
    Returns tuples ready for upsert.
    """
    params: dict[str, object] = {"pair": kraken_pair, "interval": interval_min}
    if since_ts is not None:
        params["since"] = since_ts
    url = f"{KRAKEN_BASE}/OHLC?{urllib.parse.urlencode(params)}"

    try:
        payload = _get_json(url)
    except Exception as e:
        print(f"    [WARN] Kraken {symbol} ({kraken_pair}) i={interval_min} failed: {e}")
        return []

    if payload.get("error"):
        print(f"    [WARN] Kraken {symbol} ({kraken_pair}) error: {payload['error']}")
        return []

    result = payload.get("result", {})
    candle_key = next((k for k in result.keys() if k != "last"), None)
    if not candle_key:
        return []

    raw = result[candle_key]
    if limit_recent:
        raw = raw[-limit_recent:]

    rows: list[tuple] = []
    for c in raw:
        # Kraken format: [time, open, high, low, close, vwap, volume, count]
        ts_sec = int(c[0])
        open_f = float(c[1])
        high_f = float(c[2])
        low_f = float(c[3])
        close_f = float(c[4])
        vol_f = float(c[6])
        trade_count = int(c[7])
        rows.append(
            (
                symbol,
                "kraken",
                datetime.fromtimestamp(ts_sec, tz=timezone.utc),
                open_f,
                high_f,
                low_f,
                close_f,
                vol_f,
                close_f * vol_f,
                trade_count,
                None,
            )
        )

    time.sleep(KR_SLEEP_SEC)
    return rows


def _upsert_candles(engine, table: str, rows: list[tuple]) -> int:
    if not rows:
        return 0
    sql = f"""
        INSERT INTO {table} (
            symbol, exchange, bucket_ts, open, high, low, close,
            volume, quote_volume, trade_count, spread_avg
        ) VALUES %s
        ON CONFLICT (symbol, exchange, bucket_ts) DO UPDATE SET
            open         = EXCLUDED.open,
            high         = EXCLUDED.high,
            low          = EXCLUDED.low,
            close        = EXCLUDED.close,
            volume       = EXCLUDED.volume,
            quote_volume = EXCLUDED.quote_volume,
            trade_count  = EXCLUDED.trade_count,
            spread_avg   = COALESCE(EXCLUDED.spread_avg, {table}.spread_avg)
    """
    raw_conn = engine.raw_connection()
    try:
        with raw_conn.cursor() as cur:
            execute_values(cur, sql, rows, page_size=1000)
        raw_conn.commit()
    finally:
        raw_conn.close()
    return len(rows)


def _compute_initial_anomalies(engine, z_threshold: float = 2.8) -> int:
    """
    Compute initial Z-score anomalies from Coinbase 1h (last 30d) & 1d candles
    for both price return (%) and quote_volume spikes, so the anomalies panel
    is immediately useful before live streaming runs.
    """
    anomaly_rows: list[tuple] = []

    for tf, table, window in (("1d", "candles_1d", 20), ("1h", "candles_1h", 24)):
        with engine.connect() as conn:
            df = pd.read_sql_query(
                text(
                    f"""
                    SELECT symbol, exchange, bucket_ts, open, close, quote_volume
                    FROM {table}
                    WHERE exchange = 'coinbase'
                    ORDER BY symbol, bucket_ts
                    """
                ),
                conn,
            )

        if df.empty:
            continue

        for (symbol, exchange), g in df.groupby(["symbol", "exchange"]):
            g = g.sort_values("bucket_ts").copy()
            if len(g) < window + 2:
                continue

            # Metric 1: candle return %
            g["ret_pct"] = (g["close"] - g["open"]) / g["open"].replace(0, np.nan) * 100.0
            r_mean = g["ret_pct"].rolling(window=window, min_periods=window // 2).mean().shift(1)
            r_std = g["ret_pct"].rolling(window=window, min_periods=window // 2).std().shift(1).replace(0, np.nan)
            g["ret_z"] = (g["ret_pct"] - r_mean) / r_std

            ret_hits = g[g["ret_z"].abs() >= z_threshold].tail(5)
            for _, row in ret_hits.iterrows():
                exp = float(r_mean.loc[row.name])
                act = float(row["ret_pct"])
                z = float(row["ret_z"])
                anomaly_rows.append(
                    (
                        symbol,
                        exchange,
                        tf,
                        row["bucket_ts"].to_pydatetime(),
                        "return_pct",
                        round(act, 4),
                        round(exp, 4),
                        round(z, 3),
                        "spike" if z > 0 else "drop",
                        round(abs(act - exp), 2),
                    )
                )

            # Metric 2: USD quote_volume surge
            v_mean = g["quote_volume"].rolling(window=window, min_periods=window // 2).mean().shift(1)
            v_std = g["quote_volume"].rolling(window=window, min_periods=window // 2).std().shift(1).replace(0, np.nan)
            g["vol_z"] = (g["quote_volume"] - v_mean) / v_std

            vol_hits = g[g["vol_z"] >= z_threshold + 0.5].tail(5)
            for _, row in vol_hits.iterrows():
                exp = float(v_mean.loc[row.name])
                act = float(row["quote_volume"])
                z = float(row["vol_z"])
                dev_pct = abs(act - exp) / exp * 100.0 if exp > 0 else 0.0
                anomaly_rows.append(
                    (
                        symbol,
                        exchange,
                        tf,
                        row["bucket_ts"].to_pydatetime(),
                        "quote_volume",
                        round(act, 2),
                        round(exp, 2),
                        round(z, 3),
                        "spike",
                        round(dev_pct, 1),
                    )
                )

    if not anomaly_rows:
        return 0

    sql = """
        INSERT INTO anomalies (
            symbol, exchange, timeframe, bucket_ts, metric,
            actual_value, expected_value, z_score, direction, deviation_pct
        ) VALUES %s
        ON CONFLICT (symbol, exchange, timeframe, bucket_ts, metric) DO UPDATE SET
            actual_value   = EXCLUDED.actual_value,
            expected_value = EXCLUDED.expected_value,
            z_score        = EXCLUDED.z_score,
            direction      = EXCLUDED.direction,
            deviation_pct  = EXCLUDED.deviation_pct
    """
    raw_conn = engine.raw_connection()
    try:
        with raw_conn.cursor() as cur:
            execute_values(cur, sql, anomaly_rows, page_size=500)
        raw_conn.commit()
    finally:
        raw_conn.close()
    return len(anomaly_rows)


def main() -> None:
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    start_1d_cb = now - timedelta(days=365)
    start_1h_cb = now - timedelta(days=30)
    start_1m_cb = now - timedelta(minutes=120)

    engine = get_engine()
    drop_legacy_sales(engine)
    create_market_schema(engine)
    ensure_auth_and_chat_tables(engine)
    seed_assets(engine)

    totals = {"candles_1d": 0, "candles_1h": 0, "candles_1m": 0}
    print(f"\nBackfilling {len(ASSETS)} pairs from Coinbase & Kraken (now={now.isoformat()}) ...\n")

    for i, asset in enumerate(ASSETS, start=1):
        sym = asset["symbol"]
        cb_id = asset["coinbase_id"]
        kr_pair = asset["kraken_rest_pair"]
        print(f"[{i:02d}/{len(ASSETS)}] {sym} ({asset['category']})")

        # ── 1d candles ────────────────────────────────────────────────────────
        cb_1d = _fetch_coinbase_candles(cb_id, 86400, start_1d_cb, now)
        kr_1d = _fetch_kraken_ohlc(sym, kr_pair, 1440)  # up to 720 days
        n_1d = _upsert_candles(engine, "candles_1d", cb_1d + kr_1d)
        totals["candles_1d"] += n_1d

        # ── 1h candles ────────────────────────────────────────────────────────
        cb_1h = _fetch_coinbase_candles(cb_id, 3600, start_1h_cb, now)
        kr_1h = _fetch_kraken_ohlc(sym, kr_pair, 60)  # up to 720 hours / 30 days
        n_1h = _upsert_candles(engine, "candles_1h", cb_1h + kr_1h)
        totals["candles_1h"] += n_1h

        # ── 1m candles (recent 2h snapshot) ───────────────────────────────────
        cb_1m = _fetch_coinbase_candles(cb_id, 60, start_1m_cb, now)
        kr_1m = _fetch_kraken_ohlc(sym, kr_pair, 1, limit_recent=120)
        n_1m = _upsert_candles(engine, "candles_1m", cb_1m + kr_1m)
        totals["candles_1m"] += n_1m

        print(
            f"    1d={len(cb_1d)}cb+{len(kr_1d)}kr | "
            f"1h={len(cb_1h)}cb+{len(kr_1h)}kr | "
            f"1m={len(cb_1m)}cb+{len(kr_1m)}kr"
        )

    print("\nComputing initial Z-score anomalies ...")
    n_anom = _compute_initial_anomalies(engine)
    print(f"Upserted {n_anom} initial anomaly alerts.")

    print("\n=== Backfill Complete ===")
    for k, v in totals.items():
        print(f"  {k}: {v:,} rows upserted")
    print(f"  anomalies: {n_anom:,} rows upserted")


if __name__ == "__main__":
    main()
