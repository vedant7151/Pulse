"""
event_bus.py — Swappable EventBus abstraction for Phase 2.

Modes (controlled by EVENT_BUS env var):
  - `direct` (default): in-process asyncio.Queue — runs immediately with no Docker/Kafka.
  - `kafka`: Redpanda / Apache Kafka via `aiokafka` (KAFKA_BOOTSTRAP_SERVERS).
             Switch on later without changing producer or consumer logic!
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from abc import ABC, abstractmethod
from collections import defaultdict
from typing import Any, AsyncIterator

logger = logging.getLogger("pulse.event_bus")


class EventBus(ABC):
    mode: str

    @abstractmethod
    async def start(self) -> None: ...

    @abstractmethod
    async def stop(self) -> None: ...

    @abstractmethod
    async def publish(self, topic: str, payload: dict[str, Any], key: str | None = None) -> None: ...

    @abstractmethod
    def subscribe(self, topics: list[str], group_id: str = "pulse-consumer") -> AsyncIterator[tuple[str, dict[str, Any]]]: ...


class DirectEventBus(EventBus):
    """In-process fan-out EventBus backed by bounded asyncio queues."""

    mode = "direct"

    def __init__(self, max_queue_size: int = 10_000) -> None:
        self._max_queue_size = max_queue_size
        self._subscribers: dict[str, list[asyncio.Queue]] = defaultdict(list)
        self._dropped: int = 0
        self._published: int = 0
        self._running = False

    async def start(self) -> None:
        self._running = True
        logger.info("DirectEventBus started (in-memory mode, no Kafka/Docker).")

    async def stop(self) -> None:
        self._running = False
        # Wake blocked subscribers cleanly with sentinel None
        for qs in self._subscribers.values():
            for q in qs:
                try:
                    q.put_nowait(None)
                except asyncio.QueueFull:
                    pass
        logger.info(
            "DirectEventBus stopped (published=%d, dropped=%d).",
            self._published,
            self._dropped,
        )

    @property
    def stats(self) -> dict[str, int]:
        return {"published": self._published, "dropped": self._dropped}

    async def publish(self, topic: str, payload: dict[str, Any], key: str | None = None) -> None:
        self._published += 1
        for q in list(self._subscribers.get(topic, ())):
            if q.full():
                # Drop oldest event under backpressure rather than stalling WebSocket reader
                try:
                    q.get_nowait()
                    self._dropped += 1
                except asyncio.QueueEmpty:
                    pass
            try:
                q.put_nowait((topic, payload))
            except asyncio.QueueFull:
                self._dropped += 1

    async def subscribe(
        self, topics: list[str], group_id: str = "pulse-consumer"
    ) -> AsyncIterator[tuple[str, dict[str, Any]]]:
        q: asyncio.Queue = asyncio.Queue(maxsize=self._max_queue_size)
        for topic in topics:
            self._subscribers[topic].append(q)
        try:
            while self._running or not q.empty():
                item = await q.get()
                if item is None:
                    break
                yield item
        finally:
            for topic in topics:
                if q in self._subscribers.get(topic, []):
                    self._subscribers[topic].remove(q)


class KafkaEventBus(EventBus):
    """
    Kafka / Redpanda EventBus backed by `aiokafka`.
    Used when EVENT_BUS=kafka and KAFKA_BOOTSTRAP_SERVERS is reachable.
    """

    mode = "kafka"

    def __init__(self, bootstrap_servers: str) -> None:
        self._bootstrap_servers = bootstrap_servers
        self._producer = None

    async def start(self) -> None:
        try:
            from aiokafka import AIOKafkaProducer
        except ImportError as exc:
            raise RuntimeError(
                "EVENT_BUS=kafka requires `aiokafka`. Install with: pip install aiokafka"
            ) from exc

        self._producer = AIOKafkaProducer(
            bootstrap_servers=self._bootstrap_servers,
            value_serializer=lambda v: json.dumps(v).encode("utf-8"),
            key_serializer=lambda k: k.encode("utf-8") if k else None,
            compression_type="gzip",
            linger_ms=20,
        )
        await self._producer.start()
        logger.info("KafkaEventBus started (bootstrap=%s).", self._bootstrap_servers)

    async def stop(self) -> None:
        if self._producer is not None:
            await self._producer.stop()
            self._producer = None
        logger.info("KafkaEventBus stopped.")

    async def publish(self, topic: str, payload: dict[str, Any], key: str | None = None) -> None:
        if self._producer is None:
            raise RuntimeError("KafkaEventBus producer not started.")
        await self._producer.send(topic, value=payload, key=key)

    async def subscribe(
        self, topics: list[str], group_id: str = "pulse-consumer"
    ) -> AsyncIterator[tuple[str, dict[str, Any]]]:
        from aiokafka import AIOKafkaConsumer

        consumer = AIOKafkaConsumer(
            *topics,
            bootstrap_servers=self._bootstrap_servers,
            group_id=group_id,
            auto_offset_reset="latest",
            value_deserializer=lambda b: json.loads(b.decode("utf-8")),
            enable_auto_commit=True,
        )
        await consumer.start()
        try:
            async for msg in consumer:
                yield msg.topic, msg.value
        finally:
            await consumer.stop()


def get_event_bus() -> EventBus:
    """Create the configured EventBus instance from environment variables."""
    mode = os.getenv("EVENT_BUS", "direct").strip().lower()
    if mode == "kafka":
        bootstrap = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
        return KafkaEventBus(bootstrap_servers=bootstrap)
    return DirectEventBus()
