"""
chat_agent.py — Phase 6 Groq tool-calling agent for Pulse Crypto Intelligence.

Tools exposed to the LLM:
  1. get_live_snapshot(symbol?)         -> instant in-memory / Redis live state
  2. get_recent_anomalies(...)          -> persisted Z-score alerts table
  3. get_forecast(symbol, timeframe)    -> precomputed Prophet forecast + MAPE %
  4. get_exchange_spreads(...)          -> Coinbase vs Kraken comparison
  5. run_analytics_sql(sql)             -> sqlglot AST guard + pulse_readonly DB role
                                           with automatic self-correction retry loop!

Also provides:
  - infer_chart_spec(rows, tool_name)   -> Recharts spec for inline chat mini-charts
  - server-side sentiment tagging       -> replaces naive frontend keyword matching
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from typing import Any

from openai import OpenAI
from sqlalchemy import text

from db import get_engine, run_readonly_sql
from forecasting import get_anomalies, get_forecast
from sql_guard import validate_readonly_sql
from state import state

logger = logging.getLogger("pulse.chat_agent")

# ── OpenAI/Groq tool schemas ──────────────────────────────────────────────────
TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_live_snapshot",
            "description": (
                "Get the latest live price, 24h change %, bid/ask spread, and volume "
                "from the real-time Coinbase & Kraken stream (instant, no SQL needed). "
                "Use this for 'right now', 'current price', or live ticker questions."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "symbol": {
                        "type": "string",
                        "description": "Optional pair like 'BTC-USD' or 'ETH-USD'. Omit for top coins overview.",
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_recent_anomalies",
            "description": (
                "Fetch recent statistical Z-score price return or USD volume anomaly alerts. "
                "Use this for questions about spikes, drops, unusual activity, or alerts."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "symbol": {"type": "string", "description": "Optional symbol like 'BTC-USD'."},
                    "timeframe": {"type": "string", "enum": ["1m", "1h", "1d"]},
                    "direction": {"type": "string", "enum": ["spike", "drop"]},
                    "limit": {"type": "integer", "description": "Max rows (default 10, max 25)."},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_forecast",
            "description": (
                "Get the latest precomputed Facebook Prophet price forecast, 80% confidence "
                "interval, and historical backtest MAPE % accuracy for a crypto pair."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "symbol": {
                        "type": "string",
                        "description": "Pair symbol such as 'BTC-USD', 'ETH-USD', 'SOL-USD', 'DOGE-USD', 'TAO-USD'.",
                    },
                    "timeframe": {
                        "type": "string",
                        "enum": ["1d", "1h"],
                        "description": "'1d' for 14-day forecast (default), '1h' for 24-hour forecast.",
                    },
                },
                "required": ["symbol"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_exchange_spreads",
            "description": (
                "Compare latest prices between Coinbase and Kraken across tracked pairs "
                "to spot exchange price gaps / arbitrage spreads."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "symbol": {"type": "string", "description": "Optional single pair like 'BTC-USD'."},
                    "limit": {"type": "integer", "description": "Max pairs to return (default 10)."},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_analytics_sql",
            "description": (
                "Execute a read-only PostgreSQL SELECT query against the analytics tables "
                "(assets, candles_1m, candles_1h, candles_1d, anomalies, forecasts, stream_health) "
                "for historical trends, sector comparisons, aggregations, or correlations. "
                "Always use quote_volume (USD) when comparing volume across coins."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "sql": {
                        "type": "string",
                        "description": "One valid read-only PostgreSQL SELECT (or WITH ... SELECT) query.",
                    }
                },
                "required": ["sql"],
            },
        },
    },
]

DB_SCHEMA = """
Tables (PostgreSQL — read-only role `pulse_readonly`, ONLY these tables exist):
  assets(symbol PK, name, base_currency, quote_currency, category, coinbase_id, kraken_rest_pair, kraken_ws_symbol, is_active)
    -- category: 'Layer 1', 'Payments', 'Layer 2', 'DeFi', 'AI & DePIN', 'Meme', 'Gaming', 'Stablecoin'
  candles_1m(symbol, exchange, bucket_ts, open, high, low, close, volume, quote_volume, trade_count, spread_avg)
  candles_1h(symbol, exchange, bucket_ts, open, high, low, close, volume, quote_volume, trade_count, spread_avg)
  candles_1d(symbol, exchange, bucket_ts, open, high, low, close, volume, quote_volume, trade_count, spread_avg)
    -- exchange: 'coinbase' or 'kraken' (default 'coinbase')
    -- quote_volume = USD volume (always use quote_volume when comparing different coins!)
  anomalies(symbol, exchange, timeframe, bucket_ts, metric, actual_value, expected_value, z_score, direction, deviation_pct)
  forecasts(run_at, symbol, timeframe, horizon_periods, target_ts, yhat, yhat_lower, yhat_upper)
  stream_health(exchange, last_tick_at, ticks_per_min, status, updated_at)
"""


def _normalize_symbol(sym: str | None) -> str | None:
    if not sym:
        return None
    s = sym.strip().upper().replace("/", "-")
    if "-" not in s:
        s = f"{s}-USD"
    return s


def _get_freshness() -> str:
    cached = state.cache_get("meta:freshness_str")
    if cached:
        return cached
    try:
        engine = get_engine()
        with engine.connect() as conn:
            max_ts = conn.execute(text("SELECT MAX(bucket_ts) FROM candles_1h")).scalar()
        res = str(max_ts) if max_ts else "unknown"
    except Exception:
        res = "unknown"
    state.cache_set("meta:freshness_str", res, ttl_sec=60.0)
    return res


def _system_prompt() -> str:
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    latest_h = _get_freshness()
    return f"""You are Pulse AI, a sharp crypto market intelligence assistant.
Current UTC time: {now_iso}
Latest 1h candle in DB: {latest_h}

Choose the BEST single tool for the user's question:
- Live/current prices -> `get_live_snapshot`
- Unusual spikes/drops/alerts -> `get_recent_anomalies`
- Future price prediction / Prophet forecast -> `get_forecast`
- Coinbase vs Kraken difference/spread -> `get_exchange_spreads`
- Historical trends, sector totals, rankings, custom aggregations -> `run_analytics_sql`

If `run_analytics_sql` returns an error or safety rejection, fix the SQL and retry ONCE.
When answering: write 2–3 crisp, plain-English sentences leading with the exact coin, number, or percentage. Do not expose raw SQL in your prose.

{DB_SCHEMA}"""


# ── Tool executors ────────────────────────────────────────────────────────────
def _exec_live_snapshot(args: dict[str, Any]) -> tuple[list[dict[str, Any]], str | None, str | None]:
    sym = _normalize_symbol(args.get("symbol"))
    snaps = state.all_snapshots()
    if sym:
        rows = [s for s in snaps if s.get("symbol") == sym]
    else:
        # Prefer Coinbase snapshot per pair, sorted by 24h change descending
        by_sym: dict[str, dict[str, Any]] = {}
        for s in snaps:
            k = s["symbol"]
            if k not in by_sym or s["exchange"] == "coinbase":
                by_sym[k] = s
        rows = sorted(
            by_sym.values(),
            key=lambda x: abs(float(x.get("change_24h_pct") or 0)),
            reverse=True,
        )[:12]
    clean = [
        {
            "symbol": r["symbol"],
            "exchange": r["exchange"],
            "price": round(float(r["price"]), 6) if r.get("price") is not None else None,
            "change_24h_pct": r.get("change_24h_pct"),
            "spread_pct": r.get("spread_pct"),
            "volume_24h": round(float(r["volume_24h"]), 2) if r.get("volume_24h") is not None else None,
        }
        for r in rows
    ]
    return clean, None, None


def _exec_anomalies(args: dict[str, Any]) -> tuple[list[dict[str, Any]], str | None, str | None]:
    sym = _normalize_symbol(args.get("symbol"))
    tf = args.get("timeframe")
    direction = args.get("direction")
    limit = min(max(int(args.get("limit") or 10), 1), 25)
    rows = get_anomalies(limit=limit, symbol=sym, timeframe=tf, direction=direction)
    return rows, None, None


def _exec_forecast(args: dict[str, Any]) -> tuple[list[dict[str, Any]], str | None, str | None]:
    sym = _normalize_symbol(args.get("symbol")) or "BTC-USD"
    tf = args.get("timeframe") or "1d"
    res = get_forecast(sym, timeframe=tf)
    if "error" in res:
        return [], None, res["error"]
    data = res.get("data") or []
    if not data:
        return [], None, f"No precomputed {tf} forecast stored for {sym} yet. Admins can run POST /forecast/{sym}/run."
    # Attach compact summary fields on returned rows (keep last 20 historical + all future)
    trimmed = data[-44:]
    for r in trimmed:
        r["mape_pct"] = res.get("mape_pct")
        r["confidence_interval"] = "80%"
    return trimmed, None, None


def _exec_spreads(args: dict[str, Any]) -> tuple[list[dict[str, Any]], str | None, str | None]:
    sym = _normalize_symbol(args.get("symbol"))
    limit = min(max(int(args.get("limit") or 10), 1), 30)
    where = "WHERE a.symbol = :sym" if sym else ""
    params: dict[str, Any] = {"lim": limit}
    if sym:
        params["sym"] = sym
    sql = f"""
        WITH latest AS (
            SELECT DISTINCT ON (symbol, exchange) symbol, exchange, close
            FROM candles_1h
            ORDER BY symbol, exchange, bucket_ts DESC
        )
        SELECT a.symbol, a.category,
               ROUND(cb.close::numeric, 6) AS coinbase_price,
               ROUND(kr.close::numeric, 6) AS kraken_price,
               CASE WHEN kr.close > 0
                    THEN ROUND(((cb.close - kr.close) / kr.close * 100)::numeric, 4)
                    ELSE 0 END AS diff_pct
        FROM assets a
        JOIN latest cb ON cb.symbol = a.symbol AND cb.exchange = 'coinbase'
        JOIN latest kr ON kr.symbol = a.symbol AND kr.exchange = 'kraken'
        {where}
        ORDER BY ABS(cb.close - kr.close) / NULLIF(kr.close, 0) DESC
        LIMIT :lim
    """
    engine = get_engine()
    with engine.connect() as conn:
        rows = [dict(r) for r in conn.execute(text(sql), params).mappings().all()]
    for r in rows:
        for k in ("coinbase_price", "kraken_price", "diff_pct"):
            if r.get(k) is not None:
                r[k] = float(r[k])
    return rows, None, None


def _exec_sql(args: dict[str, Any]) -> tuple[list[dict[str, Any]], str, str | None]:
    sql = (args.get("sql") or "").strip()
    ok, reason = validate_readonly_sql(sql)
    if not ok:
        return [], sql, f"Safety guard rejected SQL: {reason}"
    try:
        rows = run_readonly_sql(sql)
        # Convert Decimal / datetime cleanly for JSON & charting
        norm_rows = []
        for r in rows:
            clean = {}
            for k, v in r.items():
                if hasattr(v, "isoformat"):
                    clean[k] = v.isoformat()
                elif type(v).__name__ == "Decimal":
                    clean[k] = float(v)
                else:
                    clean[k] = v
            norm_rows.append(clean)
        return norm_rows, sql, None
    except Exception as exc:
        return [], sql, f"PostgreSQL execution error: {exc}"


def _dispatch_tool(name: str, args: dict[str, Any]) -> tuple[list[dict[str, Any]], str | None, str | None]:
    if name == "get_live_snapshot":
        return _exec_live_snapshot(args)
    if name == "get_recent_anomalies":
        return _exec_anomalies(args)
    if name == "get_forecast":
        return _exec_forecast(args)
    if name == "get_exchange_spreads":
        return _exec_spreads(args)
    if name == "run_analytics_sql":
        return _exec_sql(args)
    return [], None, f"Unknown tool: {name}"


# ── Inline mini-chart inference ───────────────────────────────────────────────
def infer_chart_spec(rows: list[dict[str, Any]], tool_name: str | None) -> dict[str, Any] | None:
    """
    Build a compact Recharts specification when rows are suitable for visual display.
    Returns None if fewer than 2 rows or no numeric metric exists.
    """
    if not rows or len(rows) < 2:
        return None

    sample = rows[0]
    keys = list(sample.keys())

    # Special case: Prophet forecast overlay
    if tool_name == "get_forecast" and "actual" in keys and "forecast" in keys:
        return {
            "type": "line",
            "title": "Forecast vs. Actual",
            "x_key": "label",
            "series": [
                {"key": "actual", "label": "Actual", "color": "#38bdf8"},
                {"key": "forecast", "label": "Forecast", "color": "#34d399"},
            ],
            "data": [
                {
                    "label": r.get("label") or str(r.get("ts", ""))[:10],
                    "actual": r.get("actual"),
                    "forecast": r.get("forecast"),
                }
                for r in rows[-36:]
            ],
        }

    # Special case: Exchange spreads
    if tool_name == "get_exchange_spreads" and "diff_pct" in keys:
        return {
            "type": "bar",
            "title": "Coinbase − Kraken (%)",
            "x_key": "symbol",
            "series": [{"key": "diff_pct", "label": "Spread %", "color": "#3b82f6"}],
            "data": [
                {"symbol": str(r["symbol"]).replace("-USD", ""), "diff_pct": r["diff_pct"]}
                for r in rows[:12]
            ],
        }

    # Identify numeric columns & best x-axis column
    def is_num(v: Any) -> bool:
        return isinstance(v, (int, float)) and not isinstance(v, bool)

    num_keys = [
        k for k in keys
        if k.lower() not in ("id", "row_id", "mape_pct")
        and any(is_num(r.get(k)) for r in rows[:5])
    ]
    if not num_keys:
        return None

    time_keys = [k for k in keys if any(t in k.lower() for t in ("ts", "date", "time", "day", "hour", "month", "label"))]
    label_keys = [k for k in keys if k not in num_keys and k not in time_keys]

    if time_keys:
        x_key = time_keys[0]
        y_key = next(
            (k for k in num_keys if any(m in k.lower() for m in ("close", "price", "volume", "avg", "pct", "z_score"))),
            num_keys[0],
        )
        return {
            "type": "line",
            "title": f"{y_key} over time",
            "x_key": x_key,
            "series": [{"key": y_key, "label": y_key, "color": "#38bdf8"}],
            "data": [
                {x_key: str(r.get(x_key, ""))[:16].replace("T", " "), y_key: r.get(y_key)}
                for r in rows[:40]
            ],
        }

    if label_keys:
        x_key = label_keys[0]
        y_key = next(
            (k for k in num_keys if any(m in k.lower() for m in ("volume", "change", "z_score", "diff", "return", "price", "close"))),
            num_keys[0],
        )
        return {
            "type": "bar",
            "title": f"{y_key} by {x_key}",
            "x_key": x_key,
            "series": [{"key": y_key, "label": y_key, "color": "#8b5cf6"}],
            "data": [
                {x_key: str(r.get(x_key, "")).replace("-USD", "")[:14], y_key: r.get(y_key)}
                for r in rows[:12]
            ],
        }

    return None


def classify_sentiment(answer_text: str, client: OpenAI, model: str) -> str:
    """Lightweight server-side sentiment classification."""
    if not answer_text or not answer_text.strip():
        return "neutral"
    try:
        resp = client.chat.completions.create(
            model=model,
            max_tokens=160,
            temperature=0.0,
            messages=[
                {
                    "role": "system",
                    "content": "Classify market sentiment of the text. Reply with EXACTLY one word: positive, negative, or neutral.",
                },
                {"role": "user", "content": answer_text[:600]},
            ],
        )
        word = (resp.choices[0].message.content or "").strip().lower().strip(".")
        if word in ("positive", "negative", "neutral"):
            return word
    except Exception:
        pass
    return "neutral"


# ── Main Agent Loop (tool selection + SQL self-correction) ────────────────────
def run_agent_step(
    client: OpenAI,
    model: str,
    question: str,
    history: list[dict[str, Any]],
    max_rounds: int = 3,
) -> dict[str, Any]:
    """
    Runs Groq tool-calling loop with automatic SQL self-correction retry.
    Returns structured context ready to synthesize/stream the final answer.
    """
    messages: list[dict[str, Any]] = [{"role": "system", "content": _system_prompt()}]
    for h in history[-4:]:
        messages.append({"role": "user", "content": h["question"]})
        if h.get("answer"):
            messages.append({"role": "assistant", "content": h["answer"]})
    messages.append({"role": "user", "content": question})

    last_tool: str | None = None
    last_sql: str | None = None
    last_rows: list[dict[str, Any]] = []
    last_error: str | None = None
    sql_attempts = 0
    retried = False
    direct_answer: str | None = None

    for _round in range(max_rounds):
        resp = client.chat.completions.create(
            model=model,
            messages=messages,
            tools=TOOLS,
            tool_choice="auto",
            temperature=0.1,
            max_tokens=1000,
        )
        choice = resp.choices[0].message

        if not choice.tool_calls:
            # Model produced final text directly (no further tool calls)
            direct_answer = (choice.content or "").strip()
            break

        # Append assistant tool-call message
        messages.append(
            {
                "role": "assistant",
                "content": choice.content or "",
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                    }
                    for tc in choice.tool_calls
                ],
            }
        )

        # Execute each requested tool call (usually 1)
        need_retry = False
        for tc in choice.tool_calls:
            name = tc.function.name
            try:
                args = json.loads(tc.function.arguments or "{}")
            except Exception:
                args = {}

            rows, sql_used, err = _dispatch_tool(name, args)
            last_tool = name
            if sql_used is not None:
                last_sql = sql_used
                sql_attempts += 1
                if sql_attempts > 1:
                    retried = True
            last_error = err
            if rows:
                last_rows = rows

            if err and name == "run_analytics_sql" and sql_attempts < 2:
                need_retry = True
                tool_payload = {
                    "error": err,
                    "hint": "Fix the SQL syntax, column name, or table allowlist issue and call run_analytics_sql again.",
                }
            elif err:
                tool_payload = {"error": err}
            else:
                tool_payload = {"row_count": len(rows), "rows": rows[:25]}

            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": json.dumps(tool_payload, default=str),
                }
            )

        # If a tool succeeded with data, stop extra rounds & let caller stream the crisp synthesis
        if not need_retry and (last_rows or last_error):
            break

    chart_spec = infer_chart_spec(last_rows, last_tool)
    return {
        "tool_used": last_tool,
        "sql": last_sql,
        "rows": last_rows,
        "error": last_error if not last_rows else None,
        "retried": retried,
        "chart": chart_spec,
        "direct_answer": direct_answer,
    }
