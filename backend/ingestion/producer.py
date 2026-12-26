"""
producer.py — Dual-exchange public WebSocket producer (Coinbase Exchange + Kraken v2).

Zero auth / zero API keys required.
Normalizes all ticks into `NormalizedTick` JSON payloads and publishes them to
`TOPIC_TICKS_RAW` on the configured EventBus (`direct` now, `kafka`/Redpanda later).
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone

import websockets

from assets_config import ASSETS, COINBASE_IDS, KRAKEN_WS_TO_SYMBOL
from ingestion.event_bus import EventBus
from ingestion.models import NormalizedTick, TOPIC_TICKS_RAW, compute_spread_pct

logger = logging.getLogger("pulse.producer")

COINBASE_WS_URL = "wss://ws-feed.exchange.coinbase.com"
KRAKEN_WS_URL = "wss://ws.kraken.com/v2"
KRAKEN_WS_SYMBOLS = [a["kraken_ws_symbol"] for a in ASSETS]


def _safe_float(val) -> float | None:
    if val is None or val == "":
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _parse_coinbase_ticker(msg: dict) -> NormalizedTick | None:
    if msg.get("type") != "ticker":
        return None
    symbol = msg.get("product_id")
    price = _safe_float(msg.get("price"))
    if not symbol or price is None or price <= 0:
        return None

    bid = _safe_float(msg.get("best_bid"))
    ask = _safe_float(msg.get("best_ask"))
    size = _safe_float(msg.get("last_size")) or 0.0
    open_24h = _safe_float(msg.get("open_24h"))
    vol_24h = _safe_float(msg.get("volume_24h"))
    change_24h_pct = (
        round((price - open_24h) / open_24h * 100.0, 3)
        if open_24h and open_24h > 0
        else None
    )
    ts = msg.get("time") or datetime.now(timezone.utc).isoformat()
    return NormalizedTick(
        symbol=symbol,
        exchange="coinbase",
        price=price,
        size=size,
        bid=bid,
        ask=ask,
        spread_pct=compute_spread_pct(bid, ask),
        open_24h=open_24h,
        volume_24h=vol_24h,
        change_24h_pct=change_24h_pct,
        ts=ts,
    )


def _parse_kraken_v2_ticker(msg: dict) -> list[NormalizedTick]:
    if msg.get("channel") != "ticker" or msg.get("type") not in ("snapshot", "update"):
        return []
    out: list[NormalizedTick] = []
    now_iso = datetime.now(timezone.utc).isoformat()
    for item in msg.get("data") or []:
        ws_sym = item.get("symbol")
        symbol = KRAKEN_WS_TO_SYMBOL.get(ws_sym)
        price = _safe_float(item.get("last"))
        if not symbol or price is None or price <= 0:
            continue
        bid = _safe_float(item.get("bid"))
        ask = _safe_float(item.get("ask"))
        # Kraken v2 ticker emits `last_qty` occasionally; otherwise size=0 (volume still tracked via snapshots)
        size = _safe_float(item.get("last_qty")) or 0.0
        vol_24h = _safe_float(item.get("volume"))
        change_pct = _safe_float(item.get("change_pct"))
        out.append(
            NormalizedTick(
                symbol=symbol,
                exchange="kraken",
                price=price,
                size=size,
                bid=bid,
                ask=ask,
                spread_pct=compute_spread_pct(bid, ask),
                open_24h=None,
                volume_24h=vol_24h,
                change_24h_pct=round(change_pct, 3) if change_pct is not None else None,
                ts=now_iso,
            )
        )
    return out


class MarketProducer:
    """Streams live Coinbase & Kraken ticker ticks onto an EventBus."""

    def __init__(self, bus: EventBus) -> None:
        self.bus = bus
        self._stop_event = asyncio.Event()
        self._counts = {"coinbase": 0, "kraken": 0}

    @property
    def counts(self) -> dict[str, int]:
        return dict(self._counts)

    def stop(self) -> None:
        self._stop_event.set()

    async def _run_coinbase(self) -> None:
        backoff = 1.0
        while not self._stop_event.is_set():
            try:
                async with websockets.connect(
                    COINBASE_WS_URL,
                    ping_interval=20,
                    ping_timeout=20,
                    max_size=2**21,
                ) as ws:
                    sub = {
                        "type": "subscribe",
                        "product_ids": COINBASE_IDS,
                        "channels": ["ticker"],
                    }
                    await ws.send(json.dumps(sub))
                    logger.info("Connected to Coinbase WS (%d pairs).", len(COINBASE_IDS))
                    backoff = 1.0

                    async for raw in ws:
                        if self._stop_event.is_set():
                            break
                        msg = json.loads(raw)
                        tick = _parse_coinbase_ticker(msg)
                        if tick is None:
                            continue
                        self._counts["coinbase"] += 1
                        await self.bus.publish(
                            TOPIC_TICKS_RAW,
                            tick.to_dict(),
                            key=f"coinbase:{tick.symbol}",
                        )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if self._stop_event.is_set():
                    break
                logger.warning("Coinbase WS disconnected (%s). Reconnecting in %.1fs...", exc, backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 30.0)

    async def _run_kraken(self) -> None:
        backoff = 1.0
        while not self._stop_event.is_set():
            try:
                async with websockets.connect(
                    KRAKEN_WS_URL,
                    ping_interval=20,
                    ping_timeout=20,
                    max_size=2**21,
                ) as ws:
                    sub = {
                        "method": "subscribe",
                        "params": {
                            "channel": "ticker",
                            "symbol": KRAKEN_WS_SYMBOLS,
                            "event_trigger": "trades",
                        },
                    }
                    await ws.send(json.dumps(sub))
                    logger.info("Connected to Kraken WS v2 (%d pairs).", len(KRAKEN_WS_SYMBOLS))
                    backoff = 1.0

                    async for raw in ws:
                        if self._stop_event.is_set():
                            break
                        msg = json.loads(raw)
                        ticks = _parse_kraken_v2_ticker(msg)
                        for tick in ticks:
                            self._counts["kraken"] += 1
                            await self.bus.publish(
                                TOPIC_TICKS_RAW,
                                tick.to_dict(),
                                key=f"kraken:{tick.symbol}",
                            )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if self._stop_event.is_set():
                    break
                logger.warning("Kraken WS disconnected (%s). Reconnecting in %.1fs...", exc, backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 30.0)

    async def run(self) -> None:
        await asyncio.gather(
            self._run_coinbase(),
            self._run_kraken(),
            return_exceptions=False,
        )
