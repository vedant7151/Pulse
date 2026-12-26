"""
consumer.py — Stream aggregator, Z-score anomaly detector, and Neon batch writer.

Subscribes to `TOPIC_TICKS_RAW` from the EventBus (`direct` or `kafka`/Redpanda):
  1. Updates in-memory live snapshot per (exchange, symbol)
  2. Rolls ticks into delta OHLCV + spread_avg buckets for 1m, 1h, and 1d
  3. Batch-flushes dirty buckets + `stream_health` to Neon Postgres every N seconds
     using exact incremental delta upserts (never double-counts volume or overwrites open)
  4. Detects real-time rolling Z-score return spikes/drops on 1m bucket rollovers
  5. Publishes completed 1m candles & anomalies back onto the EventBus
     (and invokes optional `on_event` callback for Redis Pub/Sub / FastAPI WS later)
"""

from __future__ import annotations

import asyncio
import logging
import math
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable

from psycopg2.extras import execute_values
from sqlalchemy import text

from db import get_engine
from ingestion.event_bus import EventBus
from ingestion.models import (
    NormalizedTick,
    TOPIC_ALERTS_ANOMALIES,
    TOPIC_CANDLES_1M,
    TOPIC_TICKS_RAW,
    floor_bucket,
)

logger = logging.getLogger("pulse.consumer")

TIMEFRAMES = ("1m", "1h", "1d")
TABLE_FOR_TF = {"1m": "candles_1m", "1h": "candles_1h", "1d": "candles_1d"}


@dataclass(slots=True)
class DeltaBucket:
    symbol: str
    exchange: str
    bucket_ts: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float
    quote_volume: float
    trade_count: int
    spread_sum: float
    spread_count: int
    dirty: bool = True

    def update(self, tick: NormalizedTick) -> None:
        p = tick.price
        if p > self.high:
            self.high = p
        if p < self.low:
            self.low = p
        self.close = p
        self.volume += tick.size
        self.quote_volume += tick.quote_size
        self.trade_count += 1
        if tick.spread_pct is not None:
            self.spread_sum += tick.spread_pct
            self.spread_count += 1
        self.dirty = True

    def to_row_and_reset_deltas(self) -> tuple:
        spread_avg = (
            round(self.spread_sum / self.spread_count, 5)
            if self.spread_count > 0
            else None
        )
        row = (
            self.symbol,
            self.exchange,
            self.bucket_ts,
            self.open,
            self.high,
            self.low,
            self.close,
            self.volume,
            self.quote_volume,
            self.trade_count,
            spread_avg,
        )
        # Reset additive delta counters after staging for DB upsert so future flushes
        # in the same bucket never double-count volume or trade_count!
        self.volume = 0.0
        self.quote_volume = 0.0
        self.trade_count = 0
        self.spread_sum = 0.0
        self.spread_count = 0
        self.dirty = False
        return row


class MarketConsumer:
    """Consumes normalized ticks, rolls up OHLCV candles, detects anomalies, flushes to Neon."""

    def __init__(
        self,
        bus: EventBus,
        flush_interval_sec: float = 10.0,
        z_threshold: float = 3.0,
        retention_days_1m: int = 14,
        on_event: Callable[[str, dict[str, Any]], Awaitable[None]] | None = None,
    ) -> None:
        self.bus = bus
        self.flush_interval_sec = flush_interval_sec
        self.z_threshold = z_threshold
        self.retention_days_1m = retention_days_1m
        self.on_event = on_event

        # Live latest snapshot: {(exchange, symbol): dict}
        self.live_snapshots: dict[tuple[str, str], dict[str, Any]] = {}
        # Active open delta buckets: {(tf, exchange, symbol, bucket_ts): DeltaBucket}
        self._buckets: dict[tuple[str, str, str, datetime], DeltaBucket] = {}
        # Rolling 1m return history for real-time Z-score detection
        self._ret_history: dict[tuple[str, str], deque[float]] = {}
        self._pending_anomalies: list[tuple] = []
        self._pending_closed_1m: list[dict[str, Any]] = []
        self._last_tick_at: dict[str, datetime] = {}
        self._ticks_since_flush: dict[str, int] = {"coinbase": 0, "kraken": 0}
        self._total_ticks = 0
        self._flushed_rows = 0
        self._last_prune_ts = time.monotonic()
        self._stop_event = asyncio.Event()

    @property
    def stats(self) -> dict[str, Any]:
        return {
            "total_ticks": self._total_ticks,
            "flushed_rows": self._flushed_rows,
            "active_symbols": len({sym for (_, sym) in self.live_snapshots}),
            "snapshots": len(self.live_snapshots),
        }

    def stop(self) -> None:
        self._stop_event.set()

    def _handle_tick(self, tick: NormalizedTick) -> None:
        self._total_ticks += 1
        dt = tick.dt
        key = (tick.exchange, tick.symbol)
        self._last_tick_at[tick.exchange] = dt
        self._ticks_since_flush[tick.exchange] = self._ticks_since_flush.get(tick.exchange, 0) + 1

        # 1. Update live snapshot
        self.live_snapshots[key] = tick.to_dict()

        # 2. Roll into 1m, 1h, 1d buckets
        for tf in TIMEFRAMES:
            bts = floor_bucket(dt, tf)
            bkey = (tf, tick.exchange, tick.symbol, bts)
            bucket = self._buckets.get(bkey)
            if bucket is None:
                # If an older 1m bucket existed for this (exchange, symbol), finalize it & check anomaly
                if tf == "1m":
                    self._close_older_1m_buckets(tick.exchange, tick.symbol, bts)
                bucket = DeltaBucket(
                    symbol=tick.symbol,
                    exchange=tick.exchange,
                    bucket_ts=bts,
                    open=tick.price,
                    high=tick.price,
                    low=tick.price,
                    close=tick.price,
                    volume=tick.size,
                    quote_volume=tick.quote_size,
                    trade_count=1,
                    spread_sum=tick.spread_pct or 0.0,
                    spread_count=1 if tick.spread_pct is not None else 0,
                    dirty=True,
                )
                self._buckets[bkey] = bucket
            else:
                bucket.update(tick)

    def _close_older_1m_buckets(self, exchange: str, symbol: str, new_bts: datetime) -> None:
        stale_keys = [
            k
            for k in self._buckets
            if k[0] == "1m" and k[1] == exchange and k[2] == symbol and k[3] < new_bts
        ]
        for k in stale_keys:
            b = self._buckets[k]
            self._pending_closed_1m.append(
                {
                    "symbol": b.symbol,
                    "exchange": b.exchange,
                    "bucket_ts": b.bucket_ts.isoformat(),
                    "open": b.open,
                    "high": b.high,
                    "low": b.low,
                    "close": b.close,
                }
            )
            # Rolling Z-score check on 1m candle return %
            if b.open > 0:
                ret_pct = (b.close - b.open) / b.open * 100.0
                hist = self._ret_history.setdefault((exchange, symbol), deque(maxlen=30))
                if len(hist) >= 12:
                    mean = sum(hist) / len(hist)
                    var = sum((x - mean) ** 2 for x in hist) / len(hist)
                    std = math.sqrt(var)
                    if std > 1e-6:
                        z = (ret_pct - mean) / std
                        if abs(z) >= self.z_threshold:
                            self._pending_anomalies.append(
                                (
                                    symbol,
                                    exchange,
                                    "1m",
                                    b.bucket_ts,
                                    "return_pct",
                                    round(ret_pct, 4),
                                    round(mean, 4),
                                    round(z, 3),
                                    "spike" if z > 0 else "drop",
                                    round(abs(ret_pct - mean), 2),
                                )
                            )
                hist.append(ret_pct)

    def _stage_flush(self) -> tuple[dict[str, list[tuple]], list[tuple], list[tuple]]:
        rows_by_table: dict[str, list[tuple]] = {t: [] for t in TABLE_FOR_TF.values()}
        now = datetime.now(timezone.utc)
        evict_keys = []

        for k, b in self._buckets.items():
            tf = k[0]
            if b.dirty:
                rows_by_table[TABLE_FOR_TF[tf]].append(b.to_row_and_reset_deltas())
            # Evict closed buckets from memory so RAM stays bounded forever
            age = (now - b.bucket_ts).total_seconds()
            if (tf == "1m" and age > 180) or (tf == "1h" and age > 7200) or (tf == "1d" and age > 172800):
                evict_keys.append(k)

        for k in evict_keys:
            self._buckets.pop(k, None)

        anomalies = self._pending_anomalies
        self._pending_anomalies = []

        elapsed_min = max(self.flush_interval_sec / 60.0, 1e-3)
        health_rows = []
        for ex in ("coinbase", "kraken"):
            last_ts = self._last_tick_at.get(ex)
            tpm = round(self._ticks_since_flush.get(ex, 0) / elapsed_min, 1)
            self._ticks_since_flush[ex] = 0
            status = "live" if last_ts and (now - last_ts).total_seconds() < 60 else "idle"
            health_rows.append((ex, last_ts, tpm, status, now))

        return rows_by_table, anomalies, health_rows

    def _write_to_neon_sync(
        self,
        rows_by_table: dict[str, list[tuple]],
        anomalies: list[tuple],
        health_rows: list[tuple],
    ) -> int:
        total = 0
        engine = get_engine()
        raw_conn = engine.raw_connection()
        try:
            with raw_conn.cursor() as cur:
                for table, rows in rows_by_table.items():
                    if not rows:
                        continue
                    sql = f"""
                        INSERT INTO {table} (
                            symbol, exchange, bucket_ts, open, high, low, close,
                            volume, quote_volume, trade_count, spread_avg
                        ) VALUES %s
                        ON CONFLICT (symbol, exchange, bucket_ts) DO UPDATE SET
                            high         = GREATEST({table}.high, EXCLUDED.high),
                            low          = LEAST({table}.low, EXCLUDED.low),
                            close        = EXCLUDED.close,
                            volume       = {table}.volume + EXCLUDED.volume,
                            quote_volume = {table}.quote_volume + EXCLUDED.quote_volume,
                            trade_count  = {table}.trade_count + EXCLUDED.trade_count,
                            spread_avg   = COALESCE(EXCLUDED.spread_avg, {table}.spread_avg)
                    """
                    execute_values(cur, sql, rows, page_size=500)
                    total += len(rows)

                if anomalies:
                    execute_values(
                        cur,
                        """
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
                        """,
                        anomalies,
                        page_size=200,
                    )
                    total += len(anomalies)

                if health_rows:
                    execute_values(
                        cur,
                        """
                        INSERT INTO stream_health (exchange, last_tick_at, ticks_per_min, status, updated_at)
                        VALUES %s
                        ON CONFLICT (exchange) DO UPDATE SET
                            last_tick_at  = COALESCE(EXCLUDED.last_tick_at, stream_health.last_tick_at),
                            ticks_per_min = EXCLUDED.ticks_per_min,
                            status        = EXCLUDED.status,
                            updated_at    = EXCLUDED.updated_at
                        """,
                        health_rows,
                    )
            raw_conn.commit()
        finally:
            raw_conn.close()
        return total

    def _prune_old_1m_sync(self) -> int:
        cutoff = datetime.now(timezone.utc) - timedelta(days=self.retention_days_1m)
        engine = get_engine()
        with engine.begin() as conn:
            res = conn.execute(text("DELETE FROM candles_1m WHERE bucket_ts < :cutoff"), {"cutoff": cutoff})
            return res.rowcount or 0

    async def flush_once(self) -> int:
        rows_by_table, anomalies, health_rows = self._stage_flush()
        closed_1m = self._pending_closed_1m
        self._pending_closed_1m = []

        has_work = any(rows_by_table.values()) or anomalies or any(h[1] is not None for h in health_rows)
        if not has_work:
            return 0

        written = await asyncio.to_thread(
            self._write_to_neon_sync, rows_by_table, anomalies, health_rows
        )
        self._flushed_rows += written

        # Emit closed 1m candles & anomalies onto the EventBus (for Redis/WS fanout)
        for c in closed_1m:
            await self.bus.publish(TOPIC_CANDLES_1M, c, key=f"{c['exchange']}:{c['symbol']}")
            if self.on_event:
                await self.on_event(TOPIC_CANDLES_1M, c)

        for a in anomalies:
            alert = {
                "symbol": a[0],
                "exchange": a[1],
                "timeframe": a[2],
                "bucket_ts": a[3].isoformat(),
                "metric": a[4],
                "actual_value": a[5],
                "expected_value": a[6],
                "z_score": a[7],
                "direction": a[8],
                "deviation_pct": a[9],
            }
            await self.bus.publish(TOPIC_ALERTS_ANOMALIES, alert, key=f"{alert['exchange']}:{alert['symbol']}")
            if self.on_event:
                await self.on_event(TOPIC_ALERTS_ANOMALIES, alert)

        # Hourly retention cleanup for candles_1m
        if time.monotonic() - self._last_prune_ts > 3600:
            self._last_prune_ts = time.monotonic()
            pruned = await asyncio.to_thread(self._prune_old_1m_sync)
            if pruned:
                logger.info("Pruned %d old candles_1m rows (>%dd).", pruned, self.retention_days_1m)

        return written

    async def _flush_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=self.flush_interval_sec)
            except asyncio.TimeoutError:
                pass
            try:
                n = await self.flush_once()
                if n:
                    logger.info(
                        "Flushed %d rows to Neon (total_ticks=%d, live_pairs=%d).",
                        n,
                        self._total_ticks,
                        len(self.live_snapshots),
                    )
            except Exception as exc:
                logger.exception("Flush to Neon failed: %s", exc)

    async def _consume_loop(self) -> None:
        async for topic, payload in self.bus.subscribe([TOPIC_TICKS_RAW]):
            if self._stop_event.is_set():
                break
            if topic != TOPIC_TICKS_RAW:
                continue
            try:
                tick = NormalizedTick.from_dict(payload)
                self._handle_tick(tick)
                if self.on_event:
                    await self.on_event(TOPIC_TICKS_RAW, payload)
            except Exception as exc:
                logger.warning("Failed to process tick payload: %s", exc)

    async def run(self) -> None:
        await asyncio.gather(
            self._consume_loop(),
            self._flush_loop(),
            return_exceptions=False,
        )
