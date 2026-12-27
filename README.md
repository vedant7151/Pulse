# Pulse — Live Crypto Market Intelligence Platform

[![Live Demo](https://img.shields.io/badge/Live%20Demo-pulse--orcin--mu.vercel.app-2563eb?style=for-the-badge&logo=vercel&logoColor=white)](https://pulse-orcin-mu.vercel.app)

An end-to-end real-time market intelligence platform powered by **FastAPI**, **React/Vite**, **Coinbase Exchange & Kraken v2 public WebSockets**, **Neon PostgreSQL**, **Upstash Redis**, **Facebook Prophet**, and the **Groq API** (`openai/gpt-oss-120b`).

Streams **30 USD crypto pairs across 8 sectors** with zero exchange API keys required, rolls up ticks into `1m` / `1h` / `1d` candles, detects Z-score anomalies in real time, runs background Prophet forecasts with backtest accuracy (`MAPE %`), and provides a tool-calling AI assistant with SQL self-correction and inline charts.

---

## Live Demo

- **URL:** [https://pulse-orcin-mu.vercel.app](https://pulse-orcin-mu.vercel.app)
- **Demo accounts:**
  - `admin` / `password123` *(full access: Ask the Data, Run Forecast, Export PDF)*
  - `viewer` / `viewer123` *(read-only dashboard)*

<details>
<summary><b>📸 Screenshots & Live Demo Gallery (click to expand)</b></summary>

<br />

#### Live Market AI Summary & Ticker Strip
![Live Market AI Summary and Ticker Strip](docs/screenshots/02-dashboard-overview.png)

#### Price & USD Volume + Prophet Forecast vs. Actual (MAPE 4.76%)
![BTC-USD Price, Volume, and Prophet Forecast](docs/screenshots/03-price-and-forecast.png)

#### Sector Dominance & Coinbase vs. Kraken Spreads
![Sector Dominance Donut and Exchange Spreads](docs/screenshots/04-sectors-and-spreads.png)

#### Volatility vs. Return Scatter & Market Movers
![30d Volatility vs Return Scatter and Market Movers](docs/screenshots/05-scatter-and-movers.png)

#### 30-Day Correlation Heatmap & Z-Score Anomalies
![Correlation Heatmap and Anomaly Alerts](docs/screenshots/06-heatmap-and-anomalies.png)

#### Ask the Data — Tool-Calling AI Assistant (Inline Chart)
![Ask the Data Inline Bar Chart](docs/screenshots/07-ai-chat-chart.png)

#### Ask the Data — Results Table, Sentiment & SQL Inspector
![Ask the Data Results Table and Sentiment](docs/screenshots/08-ai-chat-table.png)

#### Login Page
![Pulse Login Page](docs/screenshots/01-login.png)

</details>

<details>
<summary><b>AWS Cloud Deployment Screenshots (EC2 · ECR · CloudWatch · SSM — click to expand)</b></summary>

<br />

*Deployed on Amazon EC2 (`t3.medium`, `ap-south-1`) with private Amazon ECR images, encrypted SSM Parameter Store `SecureString` secrets, least-privilege IAM instance profile (`IMDSv2: Required`, no SSH port 22), and live CloudWatch Logs (`/pulse/docker`). All temporary AWS resources were terminated immediately after verification.*

#### EC2 Instance Details (`t3.medium`, IMDSv2 Required, IAM Role)
![AWS EC2 Instance Details](docs/aws%20screenshots/05-aws-ec2-instance-details.png)

#### Amazon ECR Private Repositories
![AWS ECR Repositories](docs/aws%20screenshots/06-aws-ecr-repositories.png)

#### Amazon ECR `pulse-backend` Image Tag & Digest
![AWS ECR Backend Image](docs/aws%20screenshots/07-aws-ecr-backend-image.png)

#### CloudWatch Log Group (`/pulse/docker` — `backend`, `consumer`, `producer`)
![AWS CloudWatch Log Streams](docs/aws%20screenshots/08-aws-cloudwatch-log-streams.png)

#### CloudWatch Live `consumer` Logs (10,092 ticks ingested → Neon)
![AWS CloudWatch Live Consumer Logs](docs/aws%20screenshots/09-aws-cloudwatch-consumer-logs.png)

#### SSM Parameter Store (5 encrypted `SecureString` secrets)
![AWS SSM Parameter Store](docs/aws%20screenshots/10-aws-ssm-parameters.png)

#### Live Pulse Dashboard Running on EC2
![Pulse Live Dashboard on EC2](docs/aws%20screenshots/01-ec2-dashboard-live.png)

#### `BTC-USD` Price & Prophet Forecast on EC2
![BTC-USD Price and Prophet Forecast on EC2](docs/aws%20screenshots/02-ec2-price-and-forecast.png)

#### Redpanda Console — Live Kafka Topics
![Redpanda Topics on EC2](docs/aws%20screenshots/03-redpanda-topics.png)

#### Redpanda Console — Live Streaming Tick Messages
![Redpanda Live Messages on EC2](docs/aws%20screenshots/04-redpanda-live-messages.png)

</details>

---

## Architecture

```text
Coinbase Exchange WS  ┐
  (30 pairs, no key)  ├─► MarketProducer ─► Redpanda / Kafka (`market.ticks.raw`)
Kraken Public WS v2   ┘                     (or in-process `EVENT_BUS=direct`)
                                                │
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
                               ├─ WS /ws/live & SSE /stream/live (`kafka-relay`)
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

### 3. Run the full stack with Docker Compose + Redpanda (recommended)
```bash
docker compose up -d --build
```
This launches:
- **Redpanda** (Kafka-compatible broker, no Zookeeper) — `localhost:19092` (external) / `redpanda:9092` (internal)
- **Redpanda Init** — creates `market.ticks.raw`, `market.candles.1m`, `market.alerts.anomalies`
- **Redpanda Console UI** — **http://localhost:8080** (inspect live topics, messages, lag)
- **Producer** — Coinbase + Kraken WS → Redpanda (`market.ticks.raw`)
- **Consumer** — Redpanda → Neon OHLCV rollups + Upstash Redis snapshots/Pub-Sub + anomaly alerts
- **FastAPI Backend v3** — **http://localhost:8000** (`kafka-relay` + Redis Pub/Sub + Prophet worker)
- **React Frontend (Nginx)** — **http://localhost:5173**

Stop the stack anytime with `docker compose down`.

### Published Docker Images (GitHub Container Registry)
GitHub Actions ([`docker-publish.yml`](.github/workflows/docker-publish.yml)) automatically builds and publishes both images to GHCR on every push to `main`:
- `ghcr.io/vedant7151/pulse-backend:latest`
- `ghcr.io/vedant7151/pulse-frontend:latest`

*(Docker images exceed GitHub's 100 MB per-file Git limit, so they are hosted in GHCR instead of being committed directly into the repo.)*

Pull them directly with:
```bash
docker pull ghcr.io/vedant7151/pulse-backend:latest
docker pull ghcr.io/vedant7151/pulse-frontend:latest
```

### Alternative: Run locally without Docker (`EVENT_BUS=direct`)
```bash
# Terminal 1 (backend)
cd backend
uvicorn main:app --reload --port 8000

# Terminal 2 (frontend)
cd frontend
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
├── vercel.json                  # Vercel Services config (frontend SPA + backend FastAPI)
├── docker-compose.yml           # Full 7-service stack (Redpanda, Console, Producer, Consumer, API, UI)
├── docs/
│   ├── screenshots/             # Live Vercel demo screenshots (collapsible in README)
│   └── aws screenshots/         # AWS EC2/ECR/CloudWatch/SSM screenshots (collapsible in README)
├── .github/workflows/
│   └── docker-publish.yml       # Auto-builds & pushes images to GHCR
├── backend/
│   ├── Dockerfile               # Python 3.12-slim + Prophet image
│   ├── main.py                  # FastAPI v3 app (WS/SSE, kafka-relay, market, forecast, AI, PDF)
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
