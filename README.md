# Pulse — Live Crypto Market Intelligence Platform

An end-to-end real-time market intelligence platform powered by **FastAPI**, **React/Vite**, **Coinbase Exchange & Kraken v2 public WebSockets**, **Neon PostgreSQL**, **Upstash Redis**, **Facebook Prophet**, and the **Groq API** (`openai/gpt-oss-120b`).

Streams **30 USD crypto pairs across 8 sectors** with zero exchange API keys required, rolls up ticks into `1m` / `1h` / `1d` candles, detects Z-score anomalies in real time, runs background Prophet forecasts with backtest accuracy (`MAPE %`), and provides a tool-calling AI assistant with SQL self-correction and inline charts.

---

## Architecture

```text
Coinbase Exchange WS  ┐
  (30 pairs, no key)  ├─► MarketProducer ─► EventBus (direct / Kafka-Redpanda ready)
Kraken Public WS v2   ┘                         │
                                                ▼
                                         MarketConsumer
                             (delta OHLCV + spread rollups + Z-score alerts)
                                    │                      │
                                    ▼                      ▼
                           Neon PostgreSQL           Upstash Redis
                      (assets, candles_1m/1h/1d,   (pulse:snapshots Hash,
                       anomalies, forecasts,        TTL cache, Pub/Sub,
                       stream_health, users,        slowapi rate limits)
                       chat_turns, user_chat_state)        │
                                    │                      │
                                    ▼                      ▼
                               FastAPI Backend v3.0 (JWT + pulse_readonly role)
                               ├─ WS /ws/live & SSE /stream/live
                               ├─ /market/* (candles, spreads, sectors, movers,
                               │             scatter, correlations, anomalies)
                               ├─ /forecast/* (background Prophet worker + MAPE %)
                               ├─ /summary/market (Groq AI executive summary)
                               ├─ /query & /query/stream (Groq tool-calling agent
                               │   + sqlglot AST guard + SQL self-correction)
                               └─ /export/pdf (ReportLab market report)
                                                │
                                                ▼
                               React 18 + Vite + Tailwind + Recharts
                     (Live ticker strip, 6+ chart types, Forecast vs. Actual,
                      streaming AI chat with inline mini-charts)
```

---

## Key Features

| Layer | Technology | Highlights |
|---|---|---|
| **Live Ingestion** | `websockets` (Coinbase + Kraken v2) | 30 USD pairs, 8 sectors (`Layer 1`, `Layer 2`, `DeFi`, `AI & DePIN`, `Payments`, `Meme`, `Gaming`, `Stablecoin`), zero API keys |
| **Event Bus** | `DirectEventBus` / `KafkaEventBus` | Runs in-process (`EVENT_BUS=direct`) with zero Docker; flip `EVENT_BUS=kafka` for Redpanda/Kafka |
| **Database** | Neon PostgreSQL (SQLAlchemy 2) | Incremental delta OHLCV rollups (`1m`/`1h`/`1d`), `anomalies`, `forecasts`, `stream_health` |
| **Security** | Dedicated `pulse_readonly` role + `sqlglot` | AI SQL is AST-validated (single `SELECT` on analytics allowlist only), `READ ONLY` tx, `5s` timeout |
| **Cache & Pub/Sub** | Upstash Redis (`redis-py` + `aioredis`) | Throttled `HSET` live snapshots, TTL response cache, `pulse:events` Pub/Sub, `slowapi` rate-limit store (with automatic memory fallback) |
| **ML Forecasting** | Facebook Prophet | Background worker precomputes `14d` (`1d`) & `24h` (`1h`) horizons for 10 core coins + backtest fit & `MAPE %` |
| **Anomaly Detection** | Rolling Z-score | Live `1m` return spikes/drops + historical `1h` / `1d` return & USD `quote_volume` surges |
| **AI Assistant** | Groq (`openai/gpt-oss-120b`) | 5-tool agent (`get_live_snapshot`, `get_recent_anomalies`, `get_forecast`, `get_exchange_spreads`, `run_analytics_sql`), SQL self-correction retry loop, server-side sentiment, inline Recharts mini-charts |
| **Dashboard** | React 18, Recharts, Tailwind CSS | Live WS ticker strip w/ tick flash, Price+Volume chart, Sector Dominance donut, Coinbase vs. Kraken spreads, Volatility-vs-Return scatter, 30d Correlation heatmap, Top Movers, Forecast vs. Actual, live anomaly feed |
| **PDF Export** | ReportLab | Market intelligence snapshot report (top coins, sectors, recent anomalies, AI summary) |
| **Auth** | JWT (`python-jose` + `passlib`) | 8-hour sessions, RBAC (`admin` / `viewer`) |

---

## Setup

### Prerequisites
- Python 3.11+
- Node.js 18+
- Free [Neon Postgres](https://neon.tech) database
- Free [Groq API key](https://console.groq.com/keys)
- Optional: Free [Upstash Redis](https://upstash.com) database (falls back cleanly to in-memory if omitted)

### 1. Backend environment
```bash
cd backend
python -m venv venv
# Windows: venv\Scripts\activate
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```
Fill in `GROQ_API_KEY`, `DATABASE_URL`, `SECRET_KEY`, and optionally `REDIS_URL` (use the **read/write** token for Upstash, `rediss://default:<TOKEN>@...upstash.io:6379`).

### 2. Provision schema, backfill history & create read-only role
```bash
python backfill_crypto.py      # creates schema, seeds 30 pairs, backfills Coinbase & Kraken 1d/1h/1m + anomalies
python setup_readonly_role.py  # creates `pulse_readonly` role and writes READONLY_DATABASE_URL to .env
```

### 3. Run the backend
```bash
uvicorn main:app --reload --port 8000
```
On startup, FastAPI hydrates snapshots from Neon, connects to both Coinbase & Kraken WebSockets, syncs with Redis (if configured), and runs the periodic Prophet forecast worker.

*(Optional standalone ingestion runner: `python -m ingestion.runner --duration 25`)*

### 4. Run the frontend
```bash
cd ../frontend
npm install
npm run dev
```
Open **http://localhost:5173**

Demo accounts:
- `admin` / `password123` (full access: Ask the Data, Run Forecast, PDF export)
- `viewer` / `viewer123` (read-only dashboard)

---

## Running Tests
```bash
cd backend
pytest tests/ -v
```
Covers JWT auth, all `/market/*` endpoints, Prophet forecasts, `sqlglot` AST safety guard, chat chart-spec inference, and `/health` (`db` + `readonly_role` checks).

---

## Project Structure
```text
Pulse/
├── backend/
│   ├── main.py                  # FastAPI v3 app (WS/SSE, market, forecast, AI, PDF)
│   ├── db.py                    # Neon Postgres engines + read-only timeout helper
│   ├── state.py                 # RedisStateStore (snapshots, TTL cache, Pub/Sub + memory fallback)
│   ├── schema.py                # Idempotent crypto rollup schema builder
│   ├── assets_config.py         # 30 curated Coinbase + Kraken pairs across 8 sectors
│   ├── backfill_crypto.py       # Historical 1d/1h/1m REST backfill + initial anomalies
│   ├── setup_readonly_role.py   # Provisions `pulse_readonly` Postgres role
│   ├── sql_guard.py             # sqlglot AST read-only & table allowlist validator
│   ├── forecasting.py           # Prophet worker, persisted forecasts, MAPE %, anomalies
│   ├── chat_agent.py            # Groq 5-tool agent, SQL self-correction, inline chart specs
│   ├── export_pdf.py            # ReportLab PDF market report
│   ├── auth.py                  # JWT auth & RBAC
│   ├── ingestion/
│   │   ├── models.py            # NormalizedTick & canonical topic names
│   │   ├── event_bus.py         # DirectEventBus / KafkaEventBus (Redpanda-ready)
│   │   ├── producer.py          # Dual Coinbase + Kraken v2 WebSocket producer
│   │   ├── consumer.py          # Delta OHLCV rollup writer + live Z-score detector
│   │   └── runner.py            # Standalone CLI runner
│   └── tests/
│       └── test_main.py
└── frontend/
    └── src/
        ├── App.jsx
        ├── api/client.js
        ├── context/{AuthContext,ChatContext}.jsx
        └── components/
            ├── Auth/LoginPage.jsx
            ├── Summary/WeeklySummary.jsx
            ├── Dashboard/{Dashboard,LiveTickerStrip,Charts}.jsx
            └── ChatPanel/ChatPanel.jsx
```
