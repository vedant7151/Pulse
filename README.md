# 📊 Pulse — AI-Powered Sales & Revenue Intelligence Platform

An end-to-end data intelligence platform built with FastAPI, React, the Groq API, and a
managed Postgres database (Neon or Supabase). Combines traditional BI (charts, breakdowns)
with ML forecasting, statistical anomaly detection, multi-turn AI chat, and JWT-secured
access — all on free-tier tooling, no local database file.

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                         Browser (React/Vite)                    │
│                                                                 │
│  ┌─────────────┐  ┌──────────────┐  ┌────────────────────────┐ │
│  │  Dashboard  │  │  ChatPanel   │  │   WeeklySummary Card   │ │
│  │  - Area     │  │  - Streaming │  │   - AI exec summary    │ │
│  │  - Bar      │  │    SSE       │  │   - Anomaly alerts     │ │
│  │  - Forecast │  │  - Session   │  │   - KPI pills          │ │
│  │  - Anomaly  │  │    memory    │  │                        │ │
│  └──────┬──────┘  └──────┬───────┘  └──────────┬─────────────┘ │
│         └────────────────┴──────────────────────┘              │
│                   axios / fetch (JWT Bearer)                    │
└─────────────────────────────┬───────────────────────────────────┘
                              │ HTTP / SSE
┌─────────────────────────────▼───────────────────────────────────┐
│                     FastAPI Backend                             │
│                                                                 │
│  ┌──────────┐  ┌─────────────┐  ┌──────────────────────────┐  │
│  │   Auth   │  │   Metrics   │  │       AI Pipeline        │  │
│  │  JWT     │  │  /monthly   │  │  POST /query             │  │
│  │  OAuth2  │  │  /region    │  │   1. Schema + Q → LLM    │  │
│  │  slowapi │  │  /products  │  │   2. SQL safety check    │  │
│  │  rate    │  │  /mom       │  │   3. Execute (row limit) │  │
│  │  limit   │  │  /category  │  │   4. Result + Q → LLM   │  │
│  └──────────┘  └─────────────┘  │   5. Return answer +    │  │
│                                 │      sentiment tag       │  │
│  ┌──────────────────────────┐   │  POST /query/stream      │  │
│  │   Forecasting Module     │   │   SSE token streaming    │  │
│  │  Prophet (ML forecast)   │   └──────────────────────────┘  │
│  │  Z-score anomaly detect  │                                  │
│  └──────────────────────────┘  ┌───────────────────────────┐  │
│                                 │  GET /summary/weekly      │  │
│  ┌──────────────────────────┐   │  In-memory cache (1hr)    │  │
│  │   PDF Export             │   │  Groq API → summary       │  │
│  │  ReportLab               │   └───────────────────────────┘  │
│  └──────────────────────────┘                                  │
└─────────────────────────────┬───────────────────────────────────┘
                              │
              ┌───────────────▼──────────────┐
              │  PostgreSQL (Neon / Supabase) │
              │  - sales, users, chat_turns,  │
              │    user_chat_state tables     │
              │  - Loaded once via setup_db.py│
              │  - Indexes on date/region/cat │
              └──────────────────────────────┘
                              │
              ┌───────────────▼──────────────┐
              │    Groq API (free tier)      │
              │  openai/gpt-oss-120b         │
              │  - SQL generation            │
              │  - Answer synthesis          │
              │  - Executive summary         │
              │  - Sentiment tagging         │
              └──────────────────────────────┘
```

---

## Tech Stack

| Layer | Technology |
|---|---|
| Frontend | React, Vite, Tailwind CSS, Recharts, Axios |
| Backend | FastAPI, Uvicorn, SQLAlchemy |
| Database | PostgreSQL (Neon / Supabase, free-tier managed) |
| AI / LLM | Groq API (`openai/gpt-oss-120b`) — NL→SQL, answer synthesis, summaries, sentiment |
| ML Forecasting | Facebook Prophet |
| Anomaly Detection | scipy / numpy (Z-score statistics) |
| Auth | python-jose (JWT) + passlib (password hashing) |
| Rate Limiting | slowapi |
| PDF Export | ReportLab |
| Testing | pytest + httpx |

---

## Features

| Feature | Technology | Status | Notes |
|---|---|---|---|
| JWT Authentication | python-jose + passlib | ✅ Live | 8-hour sessions, role-based, users table in Postgres |
| Database | PostgreSQL (Neon / Supabase) | ✅ Live | Free-tier managed Postgres, no local DB file |
| Revenue charts | Recharts | ✅ Live | Area, Bar, Line charts |
| ML Forecasting | Facebook Prophet | ✅ Live | Configurable lookahead + confidence bands |
| Anomaly Detection | Z-score (scipy/numpy) | ✅ Live | Monthly + weekly granularity |
| NL → SQL | Groq (openai/gpt-oss-120b) | ✅ Live | Read-only enforced, defense-in-depth validation |
| Streaming chat | SSE (Server-Sent Events) | ✅ Live | Token-by-token streaming |
| Multi-turn memory | `chat_turns` table (Postgres) | ✅ Live | 20-turn rolling window, survives restarts |
| Sentiment tagging | Groq (chained call) | ✅ Live | positive / negative / neutral |
| Weekly AI summary | Groq + in-memory cache | ✅ Live | Regenerates every hour |
| PDF export | ReportLab | ✅ Live | Tables, metrics, summary |
| Rate limiting | slowapi | ✅ Live | Per-route, per-IP |
| Automated tests | pytest + httpx | ✅ Live | Auth, metrics, SQL safety |
| User registration / password reset | — | 🔜 Planned | Currently two seeded demo accounts only |
| Refresh tokens | — | 🔜 Planned | JWTs are long-lived (8h) with no revocation |
| Schema migrations | Alembic | 🔜 Planned | `setup_db.py` recreates the schema instead of diffing |
| Structured logging / observability | Sentry or similar | 🔜 Planned | No request tracing or error monitoring yet |
| Production deploy config | nginx / gunicorn | 🔜 Planned | `uvicorn --reload` is dev-only today |
| Secrets manager | Vault / cloud KMS | 🔜 Planned | Secrets currently live in `.env` only |
| Environment profiles (dev/staging/prod) | — | 🔜 Planned | One `.env` covers all environments |
| Frontend automated tests | Vitest / RTL / Cypress | 🔜 Planned | Not started |
| CI/CD pipeline | GitHub Actions | 🔜 Planned | Not started |
| Containerization | Docker | 🔜 Planned | Not started |
| Accessibility (a11y) audit | — | 🔜 Planned | Not started |

---

## Setup

### Prerequisites
- Python 3.11+
- Node.js 18+
- `train.csv` in the project root (Superstore dataset)

### 1. Clone & enter the project
```bash
cd project-root
```

### 2. Python virtual environment
```bash
cd backend
python -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

> **Prophet note:** Installing Prophet pulls in `pystan` which compiles C++ code.
> On first install this can take 5–10 minutes. This is normal.

### 3. Create a free Postgres database
Sign up at [neon.tech](https://neon.tech) or [supabase.com](https://supabase.com) (both
have a free tier) and create a new project. Copy its connection string — it looks like
`postgresql://user:password@host/dbname?sslmode=require`.

### 4. Configure `backend/.env`
```
GROQ_API_KEY=gsk_...your-key-here...          # https://console.groq.com/keys
GROQ_MODEL=openai/gpt-oss-120b

DATABASE_URL=postgresql://user:password@host/dbname?sslmode=require

SECRET_KEY=...                                 # generate below
```
Generate a `SECRET_KEY` (used to sign JWTs — never commit a real one):
```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

### 5. Build the database schema + seed data (one time only)
```bash
python setup_db.py
```
This creates the `sales`, `users`, `chat_turns`, and `user_chat_state` tables in your
Postgres database, loads `train.csv` into `sales`, and seeds the two demo user accounts
below. Safe to re-run — `sales` is recreated each time, `users` is only seeded if empty.

### 6. Start the backend
```bash
uvicorn main:app --reload --port 8000
```

### 7. Install & start the frontend
```bash
cd ../frontend
npm install
npm run dev
```

Open: **http://localhost:5173**

Login credentials:
- `admin` / `password123` (full access)
- `viewer` / `viewer123` (read-only)

---

## API Reference

| Method | Endpoint | Auth | Description |
|---|---|---|---|
| POST | `/auth/token` | ❌ | Login, get JWT |
| GET | `/auth/me` | ✅ | Current user info |
| GET | `/metrics/monthly-revenue` | ✅ | Monthly revenue series |
| GET | `/metrics/region-breakdown` | ✅ | Sales by region |
| GET | `/metrics/top-products` | ✅ | Top 10 products |
| GET | `/metrics/mom-growth` | ✅ | Month-over-month % |
| GET | `/metrics/category-breakdown` | ✅ | Category + sub-category |
| GET | `/metrics/segment-breakdown` | ✅ | Customer segments |
| POST | `/query` | ✅ | NL → SQL → Answer |
| POST | `/query/stream` | ✅ | Streaming NL → SQL → Answer |
| GET | `/summary/weekly` | ✅ | AI executive summary (cached) |
| GET | `/forecast/revenue?periods=6` | ✅ | Prophet revenue forecast |
| GET | `/forecast/anomalies?z_threshold=2.0` | ✅ | Z-score anomalies |
| GET | `/export/pdf` | ✅ | Download PDF report |
| GET | `/health` | ❌ | Health check |

---

## Running Tests

```bash
cd backend
pytest tests/ -v
```

Tests cover: login success/failure, all protected endpoints requiring auth, SQL safety validation (SELECT-only enforcement, comment stripping, multi-statement blocking), and the health endpoint.

---

## Design Decisions

### Why SQL is validated as read-only before execution

The `/query` endpoint lets the LLM generate arbitrary SQL, which is executed against a live database. Without validation, a malformed or adversarially-crafted prompt could produce `DROP TABLE`, `DELETE`, or `INSERT` statements. The `_is_safe_select()` function enforces three layers of protection: it strips SQL comments (which could hide dangerous keywords), uses a regex blocklist for all write operations (INSERT, UPDATE, DELETE, DROP, ALTER, CREATE, REPLACE, TRUNCATE, ATTACH, PRAGMA, VACUUM), checks the statement begins with `SELECT`, and rejects multi-statement inputs containing semicolons. The query is also executed with a hardcoded `LIMIT` injected if absent, and inside a timeout. Defense-in-depth: even if one check is bypassed, the others still apply.

### Why the weekly summary is cached

The weekly summary calls the Groq API and involves several database aggregation queries. Re-running this on every page load or component mount would: (a) make users wait 2–4 seconds on every visit, (b) spend API credits unnecessarily since the underlying data doesn't change between requests, and (c) risk hitting API rate limits under concurrent load. A 1-hour TTL is a sensible default for a "weekly" summary — the data doesn't meaningfully change minute-to-minute, and a stale-by-an-hour summary is still accurate. The cache is stored in a module-level dict so it persists across requests within a single server process.

### How errors are handled

Errors are surfaced at the layer they occur with no information leakage:
- **SQL generation failure**: returns `{answer: "SQL generation failed: <reason>", result_rows: []}` — the UI shows a chat error message, not a 500.
- **SQL validation rejection**: returns a clean explanation that the query was rejected, with the raw SQL still visible so the user can debug.
- **SQL execution failure**: catches the database exception, returns a human-readable message.
- **LLM API failure**: caught at every call site; endpoints return a graceful error rather than crashing.
- **Frontend**: every data fetch is wrapped in try/catch with dedicated `error` state per component; charts show an inline "Failed to load" message rather than breaking the whole page.
- **Rate limit exceeded**: slowapi returns a `429 Too Many Requests` with a standard Retry-After header.

### Why Prophet over a simpler model

Prophet was chosen because it handles the irregular time series patterns typical of retail data: multiple seasonality levels (yearly sales cycles, promotional spikes), missing data points, and automatic change-point detection. A simple linear regression or moving average would underfit the seasonal pattern. Prophet runs entirely in Python on CPU with no GPU requirement, making it free and locally executable. The `changepoint_prior_scale=0.05` regularization prevents overfitting on the ~4-year dataset.

### Why streaming for the chat endpoint

The NL-to-answer pipeline involves two sequential LLM calls. Without streaming, users would stare at a blank area for 4–8 seconds. Server-Sent Events (SSE) let the answer appear token-by-token so the user immediately sees output. The SQL generation step is kept non-streaming (it's short and needs to be complete before the DB query can run), while the answer generation step streams. This is the pattern used in production AI products.

### Why Postgres (Neon/Supabase) instead of a local SQLite file

The project originally used a local `superstore.db` SQLite file plus a `chat_sessions.json`
file for chat memory. Both are fine for a single-developer demo but don't reflect how a
real app is deployed: a local file can't be shared between a deployed backend and your
laptop, doesn't survive a redeploy on most hosting platforms (ephemeral filesystems), and
can't handle concurrent writes safely. Moving to a managed Postgres instance (Neon or
Supabase, both free-tier) means the database is reachable from anywhere the backend runs,
user accounts and chat history persist across restarts and redeploys, and the schema
(`sales`, `users`, `chat_turns`, `user_chat_state`) is defined once in `setup_db.py`
rather than implicitly shaped by whatever pandas happened to infer from the CSV.

---

## Project Structure

```
project-root/
├── train.csv
├── .gitignore
├── README.md
├── backend/
│   ├── main.py           # FastAPI app
│   ├── db.py             # Postgres engine (Neon/Supabase)
│   ├── setup_db.py       # One-time schema + data loader
│   ├── auth.py           # JWT auth module (DB-backed users)
│   ├── forecasting.py    # Prophet + Z-score
│   ├── export_pdf.py     # ReportLab PDF
│   ├── requirements.txt
│   ├── pytest.ini
│   ├── .env              # Fill in GROQ_API_KEY, DATABASE_URL, SECRET_KEY
│   ├── .env.example
│   └── tests/
│       └── test_main.py
└── frontend/
    ├── index.html
    ├── vite.config.js
    ├── tailwind.config.js
    ├── postcss.config.js
    ├── package.json
    └── src/
        ├── main.jsx
        ├── App.jsx
        ├── index.css
        ├── api/
        │   └── client.js
        ├── context/
        │   └── AuthContext.jsx
        └── components/
            ├── Auth/
            │   └── LoginPage.jsx
            ├── Dashboard/
            │   ├── Dashboard.jsx
            │   └── Charts.jsx
            ├── ChatPanel/
            │   └── ChatPanel.jsx
            └── Summary/
                └── WeeklySummary.jsx
```
