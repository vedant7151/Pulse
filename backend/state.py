"""
state.py — Unified live state, TTL cache, and async Pub/Sub fan-out hub.

Modes:
  - `redis`  : Active automatically when REDIS_URL is set & reachable (works with
               Upstash `rediss://default:<READ_WRITE_TOKEN>@...upstash.io:6379`
               or local Redis `redis://localhost:6379/0`).
               Uses:
                 - Hash       `pulse:snapshots`      (live latest ticker per pair)
                 - String TTL `pulse:cache:{key}`    (summaries, metrics, forecasts)
                 - Pub/Sub    `pulse:events`         (fan-out to /ws/live & /stream/live)
               Includes write throttling per (exchange, symbol) to protect Upstash
               free-tier command quotas while keeping local WS updates instant.
  - `memory` : Automatic zero-config fallback when REDIS_URL is unset or offline.
"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import os
import time
from typing import Any, AsyncIterator

logger = logging.getLogger("pulse.state")

SNAPSHOT_HASH_KEY = "pulse:snapshots"
CACHE_PREFIX = "pulse:cache:"
PUBSUB_CHANNEL = "pulse:events"


def _build_redis_url() -> str | None:
    """
    Accept standard REDIS_URL (`rediss://...` or `redis://...`).
    Also accepts Upstash host/token split env vars if provided later.
    """
    url = os.getenv("REDIS_URL", "").strip()
    if url and "YOUR_READ_WRITE_TOKEN" not in url and "your_token" not in url.lower():
        return url
    return None


class StateStore:
    """In-memory live snapshots, TTL cache, and pub/sub broadcaster (fallback)."""

    mode = "memory"

    def __init__(self) -> None:
        self._snapshots: dict[tuple[str, str], dict[str, Any]] = {}
        self._cache: dict[str, tuple[float, Any]] = {}
        self._subscribers: set[asyncio.Queue] = set()
        self._last_event_ts: float | None = None
        self._events_published: int = 0

    async def start_pubsub(self) -> None:
        return None

    async def stop_pubsub(self) -> None:
        return None

    def set_snapshot(self, exchange: str, symbol: str, data: dict[str, Any]) -> None:
        self._snapshots[(exchange, symbol)] = data

    def get_snapshot(self, exchange: str, symbol: str) -> dict[str, Any] | None:
        item = self._snapshots.get((exchange, symbol))
        return dict(item) if item else None

    def all_snapshots(self) -> list[dict[str, Any]]:
        return [dict(v) for v in self._snapshots.values()]

    @property
    def snapshot_count(self) -> int:
        return len(self._snapshots)

    @property
    def subscriber_count(self) -> int:
        return len(self._subscribers)

    def cache_get(self, key: str) -> Any | None:
        entry = self._cache.get(key)
        if entry is None:
            return None
        expires_at, value = entry
        if time.monotonic() >= expires_at:
            self._cache.pop(key, None)
            return None
        return copy.deepcopy(value)

    def cache_set(self, key: str, value: Any, ttl_sec: float = 60.0) -> None:
        self._cache[key] = (time.monotonic() + ttl_sec, copy.deepcopy(value))

    def cache_invalidate(self, prefix: str = "") -> int:
        if not prefix:
            n = len(self._cache)
            self._cache.clear()
            return n
        keys = [k for k in self._cache if k.startswith(prefix)]
        for k in keys:
            self._cache.pop(k, None)
        return len(keys)

    def _fanout_local(self, event: dict[str, Any]) -> None:
        self._events_published += 1
        self._last_event_ts = time.time()
        dead: list[asyncio.Queue] = []
        for q in list(self._subscribers):
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                q.put_nowait(event)
            except Exception:
                dead.append(q)
        for q in dead:
            self._subscribers.discard(q)

    async def publish_event(self, event: dict[str, Any]) -> None:
        self._fanout_local(event)

    async def subscribe(self, max_queue_size: int = 500) -> AsyncIterator[dict[str, Any]]:
        q: asyncio.Queue = asyncio.Queue(maxsize=max_queue_size)
        self._subscribers.add(q)
        try:
            while True:
                event = await q.get()
                yield event
        finally:
            self._subscribers.discard(q)

    def status(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "redis_ok": False,
            "snapshots": len(self._snapshots),
            "active_symbols": len({s for (_, s) in self._snapshots}),
            "subscribers": len(self._subscribers),
            "cache_entries": len(self._cache),
            "events_published": self._events_published,
            "last_event_ts": self._last_event_ts,
        }


class RedisStateStore(StateStore):
    """
    Redis-backed StateStore with local write-through + graceful fallback.
    Throttles per-pair snapshot writes (default every 2.0s) and skips raw tick
    Pub/Sub spam to stay comfortably inside Upstash's free tier quota while
    keeping browser WebSockets instant and syncing candles/anomalies via Redis Pub/Sub.
    """

    mode = "redis"

    def __init__(self, redis_url: str) -> None:
        super().__init__()
        import redis

        self.redis_url = redis_url
        self._client = redis.from_url(
            redis_url,
            decode_responses=True,
            socket_timeout=3,
            socket_connect_timeout=3,
            health_check_interval=30,
        )
        self._redis_ok = False
        self._last_snap_write: dict[tuple[str, str], float] = {}
        self._snap_interval_sec = float(os.getenv("REDIS_SNAPSHOT_INTERVAL_SEC", "2.0"))
        self._pubsub_task: asyncio.Task | None = None
        self._stop_pubsub = asyncio.Event()
        self._check_connection()

    def _check_connection(self) -> bool:
        try:
            self._client.ping()
            self._redis_ok = True
            logger.info("Connected to Redis successfully (mode=redis).")
            return True
        except Exception as exc:
            self._redis_ok = False
            logger.warning("Redis unavailable (%s); falling back to in-memory StateStore.", exc)
            return False

    async def start_pubsub(self) -> None:
        if not self._redis_ok:
            return
        self._stop_pubsub.clear()
        self._pubsub_task = asyncio.create_task(self._pubsub_listener(), name="redis-pubsub")

    async def stop_pubsub(self) -> None:
        self._stop_pubsub.set()
        if self._pubsub_task:
            self._pubsub_task.cancel()
            await asyncio.gather(self._pubsub_task, return_exceptions=True)
            self._pubsub_task = None

    async def _pubsub_listener(self) -> None:
        """Listen on Redis `pulse:events` and fan out cross-worker candle/anomaly events."""
        try:
            import redis.asyncio as aioredis
        except ImportError:
            return

        client = aioredis.from_url(self.redis_url, decode_responses=True)
        pubsub = client.pubsub()
        try:
            await pubsub.subscribe(PUBSUB_CHANNEL)
            logger.info("Subscribed to Redis Pub/Sub channel `%s`.", PUBSUB_CHANNEL)
            while not self._stop_pubsub.is_set():
                msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                if msg and msg.get("type") == "message":
                    try:
                        event = json.loads(msg["data"])
                        self._fanout_local(event)
                    except Exception:
                        pass
                await asyncio.sleep(0.05)
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            logger.warning("Redis Pub/Sub listener stopped: %s", exc)
        finally:
            try:
                await pubsub.unsubscribe(PUBSUB_CHANNEL)
                await client.aclose()
            except Exception:
                pass

    def set_snapshot(self, exchange: str, symbol: str, data: dict[str, Any]) -> None:
        super().set_snapshot(exchange, symbol, data)
        if not self._redis_ok:
            return
        key = (exchange, symbol)
        now = time.monotonic()
        if now - self._last_snap_write.get(key, 0.0) < self._snap_interval_sec:
            return
        self._last_snap_write[key] = now
        try:
            self._client.hset(SNAPSHOT_HASH_KEY, f"{exchange}:{symbol}", json.dumps(data, default=str))
        except Exception as exc:
            logger.debug("Redis HSET failed: %s", exc)
            self._redis_ok = False

    def all_snapshots(self) -> list[dict[str, Any]]:
        if self._snapshots:
            return super().all_snapshots()
        if self._redis_ok:
            try:
                raw_map = self._client.hgetall(SNAPSHOT_HASH_KEY)
                out = []
                for field, val in raw_map.items():
                    data = json.loads(val)
                    ex, sym = field.split(":", 1)
                    self._snapshots[(ex, sym)] = data
                    out.append(data)
                return out
            except Exception:
                self._redis_ok = False
        return []

    def cache_get(self, key: str) -> Any | None:
        if self._redis_ok:
            try:
                raw = self._client.get(f"{CACHE_PREFIX}{key}")
                if raw is not None:
                    return json.loads(raw)
                return None
            except Exception:
                self._redis_ok = False
        return super().cache_get(key)

    def cache_set(self, key: str, value: Any, ttl_sec: float = 60.0) -> None:
        super().cache_set(key, value, ttl_sec=ttl_sec)
        if self._redis_ok:
            try:
                self._client.setex(
                    f"{CACHE_PREFIX}{key}",
                    max(1, int(ttl_sec)),
                    json.dumps(value, default=str),
                )
            except Exception:
                self._redis_ok = False

    def cache_invalidate(self, prefix: str = "") -> int:
        n = super().cache_invalidate(prefix)
        if self._redis_ok:
            try:
                pattern = f"{CACHE_PREFIX}{prefix}*"
                keys = list(self._client.scan_iter(match=pattern, count=100))
                if keys:
                    self._client.delete(*keys)
                    n = max(n, len(keys))
            except Exception:
                self._redis_ok = False
        return n

    async def publish_event(self, event: dict[str, Any]) -> None:
        # Always fan out locally immediately (zero latency for raw ticks & no quota burn)
        ev_type = event.get("type")
        if ev_type == "tick" or not self._redis_ok:
            self._fanout_local(event)
            return
        # Candles & anomalies go through Redis Pub/Sub (listener fans out locally + to other workers)
        try:
            await asyncio.to_thread(
                self._client.publish, PUBSUB_CHANNEL, json.dumps(event, default=str)
            )
            if self._pubsub_task is None or self._pubsub_task.done():
                self._fanout_local(event)
        except Exception:
            self._redis_ok = False
            self._fanout_local(event)

    def status(self) -> dict[str, Any]:
        info = super().status()
        info["mode"] = "redis" if self._redis_ok else "memory (redis fallback)"
        info["redis_ok"] = self._redis_ok
        info["snapshot_interval_sec"] = self._snap_interval_sec
        return info


def get_active_redis_url() -> str | None:
    """Return REDIS_URL only if configured and reachable (safe for slowapi storage_uri)."""
    url = _build_redis_url()
    if not url:
        return None
    try:
        import redis

        r = redis.from_url(url, socket_timeout=2, socket_connect_timeout=2)
        r.ping()
        return url
    except Exception:
        return None


def _create_state_store() -> StateStore:
    url = _build_redis_url()
    if url:
        try:
            store = RedisStateStore(url)
            if store._redis_ok:
                return store
        except Exception as exc:
            logger.warning("Could not initialize RedisStateStore (%s); using in-memory.", exc)
    return StateStore()


# Singleton used across FastAPI + background tasks
state: StateStore = _create_state_store()
