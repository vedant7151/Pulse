"""
runner.py — CLI runner for Pulse live market ingestion.

Supports three roles:
  - `both`     (default): Producer + Consumer in one process (`EVENT_BUS=direct` or `kafka`)
  - `producer`          : Coinbase + Kraken WS -> Kafka/Redpanda (`market.ticks.raw`)
  - `consumer`          : Kafka/Redpanda -> Neon rollups + Upstash Redis snapshots/Pub-Sub
                          + anomaly alerts (`market.alerts.anomalies`)

Usage:
    python -m ingestion.runner --role both
    python -m ingestion.runner --role producer
    python -m ingestion.runner --role consumer
    python -m ingestion.runner --duration 25
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
from typing import Any

from dotenv import load_dotenv

load_dotenv()

from ingestion.consumer import MarketConsumer  # noqa: E402
from ingestion.event_bus import get_event_bus  # noqa: E402
from ingestion.models import (  # noqa: E402
    TOPIC_ALERTS_ANOMALIES,
    TOPIC_CANDLES_1M,
    TOPIC_TICKS_RAW,
)
from ingestion.producer import MarketProducer  # noqa: E402
from state import state  # noqa: E402


async def _on_consumer_event(topic: str, payload: dict[str, Any]) -> None:
    """
    Sync consumer output to Redis (when REDIS_URL is configured):
      - Raw ticks update `pulse:snapshots` (throttled per pair by RedisStateStore)
      - Closed 1m candles & anomalies publish to Redis Pub/Sub `pulse:events`
    """
    if topic == TOPIC_TICKS_RAW:
        state.set_snapshot(payload["exchange"], payload["symbol"], payload)
    elif topic == TOPIC_CANDLES_1M:
        await state.publish_event({"type": "candle_1m", "data": payload})
    elif topic == TOPIC_ALERTS_ANOMALIES:
        await state.publish_event({"type": "anomaly", "data": payload})


async def run_pipeline(
    role: str = "both",
    duration: float | None = None,
    flush_interval: float = 10.0,
) -> None:
    bus = get_event_bus()
    producer = MarketProducer(bus) if role in ("both", "producer") else None
    consumer = (
        MarketConsumer(bus, flush_interval_sec=flush_interval, on_event=_on_consumer_event)
        if role in ("both", "consumer")
        else None
    )

    await bus.start()
    if consumer is not None:
        await state.start_pubsub()

    tasks: list[asyncio.Task] = []
    if producer is not None:
        tasks.append(asyncio.create_task(producer.run(), name="market-producer"))
    if consumer is not None:
        tasks.append(asyncio.create_task(consumer.run(), name="market-consumer"))

    try:
        if duration is not None:
            logging.info("Running role=%s for %.0fs (bus=%s, state=%s)...", role, duration, bus.mode, state.mode)
            await asyncio.sleep(duration)
        else:
            logging.info("Running role=%s continuously (bus=%s, state=%s).", role, bus.mode, state.mode)
            await asyncio.gather(*tasks)
    finally:
        logging.info("Shutting down role=%s cleanly...", role)
        if producer is not None:
            producer.stop()
        if consumer is not None:
            consumer.stop()
        await bus.stop()
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if consumer is not None:
            try:
                await consumer.flush_once()
            except Exception as exc:
                logging.warning("Final flush failed: %s", exc)
            await state.stop_pubsub()
        logging.info(
            "Stopped role=%s. producer=%s consumer=%s",
            role,
            producer.counts if producer else None,
            consumer.stats if consumer else None,
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Pulse live crypto ingestion runner")
    parser.add_argument(
        "--role",
        choices=("both", "producer", "consumer"),
        default=os.getenv("INGESTION_ROLE", "both"),
        help="Pipeline component to run (default: both)",
    )
    parser.add_argument("--duration", type=float, default=None, help="Run for N seconds then exit")
    parser.add_argument(
        "--flush-interval",
        type=float,
        default=float(os.getenv("FLUSH_INTERVAL_SEC", "10")),
        help="Seconds between Neon batch upserts (default: 10)",
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    )
    try:
        asyncio.run(
            run_pipeline(
                role=args.role,
                duration=args.duration,
                flush_interval=args.flush_interval,
            )
        )
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
