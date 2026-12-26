"""
models.py — Normalized event schemas shared by Producer, EventBus (Direct/Kafka),
Consumer, and (in later phases) Redis Pub/Sub and FastAPI WebSockets.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any

# Canonical Kafka / Redpanda topic names (also used as DirectEventBus channels)
TOPIC_TICKS_RAW = "market.ticks.raw"
TOPIC_CANDLES_1M = "market.candles.1m"
TOPIC_ALERTS_ANOMALIES = "market.alerts.anomalies"


@dataclass(slots=True)
class NormalizedTick:
    symbol: str
    exchange: str
    price: float
    size: float
    bid: float | None
    ask: float | None
    spread_pct: float | None
    open_24h: float | None
    volume_24h: float | None
    change_24h_pct: float | None
    ts: str  # ISO-8601 UTC

    @property
    def dt(self) -> datetime:
        return datetime.fromisoformat(self.ts.replace("Z", "+00:00")).astimezone(timezone.utc)

    @property
    def quote_size(self) -> float:
        return self.price * self.size

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "NormalizedTick":
        return cls(
            symbol=d["symbol"],
            exchange=d["exchange"],
            price=float(d["price"]),
            size=float(d.get("size") or 0.0),
            bid=float(d["bid"]) if d.get("bid") is not None else None,
            ask=float(d["ask"]) if d.get("ask") is not None else None,
            spread_pct=float(d["spread_pct"]) if d.get("spread_pct") is not None else None,
            open_24h=float(d["open_24h"]) if d.get("open_24h") is not None else None,
            volume_24h=float(d["volume_24h"]) if d.get("volume_24h") is not None else None,
            change_24h_pct=float(d["change_24h_pct"]) if d.get("change_24h_pct") is not None else None,
            ts=d["ts"],
        )


def compute_spread_pct(bid: float | None, ask: float | None) -> float | None:
    if bid is None or ask is None or bid <= 0 or ask <= 0 or ask < bid:
        return None
    mid = (bid + ask) / 2.0
    if mid <= 0:
        return None
    return round((ask - bid) / mid * 100.0, 5)


def floor_bucket(dt: datetime, timeframe: str) -> datetime:
    """Floor a UTC datetime to the start of its 1m, 1h, or 1d bucket."""
    dt = dt.astimezone(timezone.utc)
    if timeframe == "1m":
        return dt.replace(second=0, microsecond=0)
    if timeframe == "1h":
        return dt.replace(minute=0, second=0, microsecond=0)
    if timeframe == "1d":
        return dt.replace(hour=0, minute=0, second=0, microsecond=0)
    raise ValueError(f"Unsupported timeframe: {timeframe}")
