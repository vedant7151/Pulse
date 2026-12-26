"""
runner.py — Standalone CLI runner for the live Coinbase + Kraken ingestion pipeline.

Runs in `EVENT_BUS=direct` mode by default (no Docker/Kafka needed yet).
Later, set `EVENT_BUS=kafka` and `KAFKA_BOOTSTRAP_SERVERS=localhost:9092` to route
the exact same producer & consumer through Redpanda / Kafka!

Usage:
    cd backend
    python -m ingestion.runner              # run continuously (Ctrl+C to stop)
    python -m ingestion.runner --duration 25  # smoke-test for 25s, flush, and exit
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os

from dotenv import load_dotenv

load_dotenv()

from ingestion.consumer import MarketConsumer  # noqa: E402
from ingestion.event_bus import get_event_bus  # noqa: E402
from ingestion.producer import MarketProducer  # noqa: E402


async def run_pipeline(duration: float | None = None, flush_interval: float = 10.0) -> None:
    bus = get_event_bus()
    producer = MarketProducer(bus)
    consumer = MarketConsumer(bus, flush_interval_sec=flush_interval)

    await bus.start()
    producer_task = asyncio.create_task(producer.run(), name="market-producer")
    consumer_task = asyncio.create_task(consumer.run(), name="market-consumer")

    try:
        if duration is not None:
            logging.info("Running live pipeline for %.0fs (bus=%s)...", duration, bus.mode)
            await asyncio.sleep(duration)
        else:
            logging.info("Running live pipeline continuously (bus=%s). Press Ctrl+C to stop.", bus.mode)
            await asyncio.gather(producer_task, consumer_task)
    finally:
        logging.info("Shutting down pipeline cleanly...")
        producer.stop()
        consumer.stop()
        await bus.stop()
        producer_task.cancel()
        consumer_task.cancel()
        await asyncio.gather(producer_task, consumer_task, return_exceptions=True)
        # Final flush so no buffered ticks are lost on exit
        try:
            await consumer.flush_once()
        except Exception as exc:
            logging.warning("Final flush failed: %s", exc)
        logging.info(
            "Pipeline stopped. producer=%s consumer=%s",
            producer.counts,
            consumer.stats,
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Pulse live crypto ingestion runner")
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
        asyncio.run(run_pipeline(duration=args.duration, flush_interval=args.flush_interval))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
