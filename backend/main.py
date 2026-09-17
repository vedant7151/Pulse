"""
main.py — FastAPI backend for the AI-Powered Sales & Revenue Intelligence Dashboard.

Features:
- JWT authentication (login / protected routes)
- Metrics endpoints (monthly revenue, region, top products, MoM growth)
- NL→SQL query endpoint with read-only enforcement
- Streaming LLM responses via Groq (OpenAI-compatible API)
- Revenue forecasting (Prophet)
- Anomaly detection (Z-score)
- Weekly AI executive summary (cached)
- PDF export
- Rate limiting (slowapi)
"""

import json
import os
import re
import time
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Any, Optional
from uuid import uuid4

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.security import OAuth2PasswordRequestForm
from openai import OpenAI
from pydantic import BaseModel
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address
from sqlalchemy import text

from auth import Token, User, authenticate_user, create_access_token, get_current_user, require_admin
from db import get_engine
from export_pdf import generate_pdf_report
from forecasting import get_anomalies, get_forecast, get_weekly_anomalies

load_dotenv()

GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
GROQ_BASE_URL = os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1")

# ── Rate limiter ──────────────────────────────────────────────────────────────
limiter = Limiter(key_func=get_remote_address)

# ── In-memory caches ──────────────────────────────────────────────────────────
_weekly_summary_cache: dict[str, Any] = {}   # {"ts": float, "data": dict}
_CACHE_TTL = 3600  # 1 hour

# ── Chat memory (Postgres-backed — see setup_db.py for chat_turns / user_chat_state) ──
def _get_history(session_id: str, limit: int = 20) -> list[dict]:
    engine = get_engine()
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT question, sql_query AS sql, answer
                FROM chat_turns
                WHERE session_id = :sid
                ORDER BY id DESC
                LIMIT :limit
                """
            ),
            {"sid": session_id, "limit": limit},
        ).mappings().all()
    return [dict(r) for r in reversed(rows)]


def _remember_turn(session_id: str, question: str, sql: str, answer: str = "") -> None:
    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO chat_turns (session_id, question, sql_query, answer)
                VALUES (:sid, :question, :sql, :answer)
                """
            ),
            {"sid": session_id, "question": question, "sql": sql, "answer": answer},
        )


# ── DB schema for LLM context ─────────────────────────────────────────────────
DB_SCHEMA = """
Table: sales
Columns:
  row_id         INTEGER
  order_id       TEXT
  order_date     DATE
  ship_date      DATE
  ship_mode      TEXT
  customer_id    TEXT
  customer_name  TEXT
  segment        TEXT   -- 'Consumer', 'Corporate', 'Home Office'
  country        TEXT
  city           TEXT
  state          TEXT
  postal_code    TEXT
  region         TEXT   -- 'East', 'West', 'Central', 'South'
  product_id     TEXT
  category       TEXT   -- 'Furniture', 'Office Supplies', 'Technology'
  sub_category   TEXT
  product_name   TEXT
  sales          REAL

This is a PostgreSQL database. Useful date functions:
  to_char(order_date, 'YYYY-MM')       -- year-month
  to_char(order_date, 'YYYY')          -- year
  EXTRACT(YEAR FROM order_date)        -- year as number
"""

_date_range_cache: Optional[tuple[str, str]] = None


def _date_range() -> tuple[str, str]:
    """Min/max order_date in the Superstore table (historical, not today)."""
    global _date_range_cache
    if _date_range_cache is None:
        engine = get_engine()
        with engine.connect() as conn:
            row = conn.execute(
                text("SELECT MIN(order_date), MAX(order_date) FROM sales")
            ).first()
        min_d = str(row[0]) if row and row[0] else "2015-01-01"
        max_d = str(row[1]) if row and row[1] else "2018-12-31"
        _date_range_cache = (min_d, max_d)
    return _date_range_cache


def _sql_prompt(question: str, history: list[dict]) -> str:
    min_d, max_d = _date_range()
    max_year = max_d[:4]
    max_month = max_d[:7]
    history_text = ""
    if history:
        history_text = "\nPrevious conversation turns:\n"
        for h in history[-6:]:
            history_text += f"Q: {h['question']}\nSQL: {h['sql']}\n\n"
    return f"""You are a PostgreSQL expert. Given the schema below, generate ONE valid read-only SELECT query to answer the user's question.
Return ONLY the SQL inside a ```sql code block. No explanation.

Schema:
{DB_SCHEMA}
{history_text}
DATE RULES (critical — wrong dates return 0 rows):
- This table is historical Superstore data from {min_d} to {max_d} only (years 2015–2018).
- NEVER use date('now'), CURRENT_DATE, or today's calendar year. The data is not live.
- "last year" / "this year" / "recent year" = {max_year} (the latest year in the data).
- "last month" / "recent month" = {max_month}.
- Filter years with to_char(order_date, 'YYYY') = '{max_year}' (or the year the user named).

User question: {question}"""


# ── FastAPI app ───────────────────────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        engine = get_engine()
        with engine.connect() as conn:
            conn.execute(text("SELECT 1 FROM sales LIMIT 1"))
    except Exception as e:
        raise RuntimeError(
            f"Could not reach the `sales` table in Postgres ({e}). "
            "Set DATABASE_URL in backend/.env and run: python setup_db.py"
        )
    yield


app = FastAPI(title="Sales Intelligence API", version="2.0.0", lifespan=lifespan)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Helpers ───────────────────────────────────────────────────────────────────
def _is_safe_select(sql: str) -> bool:
    """Return True only if sql is a single SELECT statement."""
    cleaned = sql.strip().rstrip(";")
    # Strip comments
    cleaned = re.sub(r"--[^\n]*", "", cleaned)
    cleaned = re.sub(r"/\*.*?\*/", "", cleaned, flags=re.DOTALL)
    cleaned = cleaned.strip()

    forbidden = re.compile(
        r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|TRUNCATE|ATTACH|DETACH|PRAGMA|VACUUM)\b",
        re.IGNORECASE,
    )
    if forbidden.search(cleaned):
        return False
    if not cleaned.upper().startswith("SELECT"):
        return False
    # Multiple statements via semicolon
    if ";" in cleaned:
        return False
    return True


def _run_query(sql: str, limit: int = 200) -> list[dict]:
    """Execute a read-only SELECT and return rows as dicts."""
    # Inject LIMIT if not present
    stripped = sql.strip().rstrip(";")
    if not re.search(r"\bLIMIT\b", stripped, re.IGNORECASE):
        stripped = f"{stripped} LIMIT {limit}"
    engine = get_engine()
    with engine.connect() as conn:
        # exec_driver_sql (not text()) — LLM-generated SQL may contain literal
        # colons (e.g. Postgres `::type` casts, time strings) that text()
        # would otherwise try to parse as bind parameters.
        rows = conn.exec_driver_sql(stripped).mappings().all()
    return [dict(r) for r in rows]


def _llm_client() -> OpenAI:
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise HTTPException(status_code=500, detail="GROQ_API_KEY is not set")
    return OpenAI(api_key=api_key, base_url=GROQ_BASE_URL)


def _extract_sql(text: str) -> str:
    """Pull the first SQL block from LLM output."""
    # Try ```sql ... ``` block first
    match = re.search(r"```(?:sql)?\s*(.*?)```", text, re.DOTALL | re.IGNORECASE)
    if match:
        return match.group(1).strip()
    # Fallback: first SELECT ... encountered
    match = re.search(r"(SELECT\b.*?)(?:;|$)", text, re.DOTALL | re.IGNORECASE)
    if match:
        return match.group(1).strip()
    return text.strip()


# ── Auth endpoints ────────────────────────────────────────────────────────────
@app.post("/auth/token", response_model=Token)
async def login(form_data: OAuth2PasswordRequestForm = Depends()):
    user = authenticate_user(form_data.username, form_data.password)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
        )
    token = create_access_token(
        data={"sub": user["username"], "role": user["role"]},
        expires_delta=timedelta(minutes=60 * 8),
    )
    return Token(access_token=token, token_type="bearer", role=user["role"])


@app.get("/auth/me", response_model=User)
async def me(current_user: User = Depends(get_current_user)):
    return current_user


# ── Metrics endpoints ─────────────────────────────────────────────────────────
def _query_all(sql: str) -> list[dict]:
    engine = get_engine()
    with engine.connect() as conn:
        rows = conn.execute(text(sql)).mappings().all()
    return [dict(r) for r in rows]


@app.get("/metrics/monthly-revenue")
@limiter.limit("60/minute")
async def monthly_revenue(request: Request, current_user: User = Depends(get_current_user)):
    return _query_all(
        """
        SELECT
            to_char(order_date, 'YYYY-MM') AS month,
            ROUND(SUM(sales)::numeric, 2) AS revenue
        FROM sales
        WHERE order_date IS NOT NULL
        GROUP BY month
        ORDER BY month
        """
    )


@app.get("/metrics/region-breakdown")
@limiter.limit("60/minute")
async def region_breakdown(request: Request, current_user: User = Depends(get_current_user)):
    return _query_all(
        """
        SELECT
            region,
            ROUND(SUM(sales)::numeric, 2) AS sales,
            COUNT(DISTINCT order_id) AS orders
        FROM sales
        GROUP BY region
        ORDER BY sales DESC
        """
    )


@app.get("/metrics/top-products")
@limiter.limit("60/minute")
async def top_products(request: Request, current_user: User = Depends(get_current_user)):
    return _query_all(
        """
        SELECT
            product_name,
            sub_category,
            ROUND(SUM(sales)::numeric, 2) AS total_sales,
            COUNT(*) AS units_sold
        FROM sales
        GROUP BY product_name, sub_category
        ORDER BY total_sales DESC
        LIMIT 10
        """
    )


@app.get("/metrics/mom-growth")
@limiter.limit("60/minute")
async def mom_growth(request: Request, current_user: User = Depends(get_current_user)):
    data = _query_all(
        """
        SELECT
            to_char(order_date, 'YYYY-MM') AS month,
            ROUND(SUM(sales)::numeric, 2) AS revenue
        FROM sales
        WHERE order_date IS NOT NULL
        GROUP BY month
        ORDER BY month
        """
    )
    results = []
    for i, row in enumerate(data):
        prev_revenue = data[i - 1]["revenue"] if i > 0 else None
        growth = None
        if prev_revenue and prev_revenue != 0:
            growth = round(float(row["revenue"] - prev_revenue) / float(prev_revenue) * 100, 2)
        results.append({**row, "mom_growth_pct": growth})
    return results


@app.get("/metrics/category-breakdown")
@limiter.limit("60/minute")
async def category_breakdown(request: Request, current_user: User = Depends(get_current_user)):
    return _query_all(
        """
        SELECT
            category,
            sub_category,
            ROUND(SUM(sales)::numeric, 2) AS total_sales,
            COUNT(DISTINCT order_id) AS orders
        FROM sales
        GROUP BY category, sub_category
        ORDER BY total_sales DESC
        """
    )


@app.get("/metrics/segment-breakdown")
@limiter.limit("60/minute")
async def segment_breakdown(request: Request, current_user: User = Depends(get_current_user)):
    return _query_all(
        """
        SELECT
            segment,
            ROUND(SUM(sales)::numeric, 2) AS total_sales,
            COUNT(DISTINCT customer_id) AS customers,
            COUNT(DISTINCT order_id) AS orders
        FROM sales
        GROUP BY segment
        ORDER BY total_sales DESC
        """
    )


# ── AI endpoints ──────────────────────────────────────────────────────────────
class QueryRequest(BaseModel):
    question: str
    session_id: Optional[str] = None


class ChatHistoryBody(BaseModel):
    session_id: Optional[str] = None
    messages: list[dict] = []


@app.get("/chat/history")
@limiter.limit("60/minute")
async def get_chat_history(request: Request, current_user: User = Depends(get_current_user)):
    """Return the saved Ask-the-Data transcript for the logged-in user."""
    engine = get_engine()
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT session_id, messages FROM user_chat_state WHERE username = :u"),
            {"u": current_user.username},
        ).mappings().first()
    if not row:
        return {"session_id": None, "messages": []}
    return {"session_id": row["session_id"], "messages": row["messages"] or []}


@app.post("/chat/history")
@limiter.limit("60/minute")
async def save_chat_history(
    request: Request,
    body: ChatHistoryBody,
    current_user: User = Depends(get_current_user),
):
    """Persist the UI chat transcript so it survives refresh and server restart."""
    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO user_chat_state (username, session_id, messages, updated_at)
                VALUES (:username, :session_id, CAST(:messages AS JSONB), now())
                ON CONFLICT (username) DO UPDATE
                SET session_id = EXCLUDED.session_id,
                    messages = EXCLUDED.messages,
                    updated_at = now()
                """
            ),
            {
                "username": current_user.username,
                "session_id": body.session_id,
                "messages": json.dumps((body.messages or [])[-50:]),
            },
        )
    return {"ok": True}


@app.post("/query")
@limiter.limit("15/minute")
async def nl_query(
    request: Request,
    body: QueryRequest,
    current_user: User = Depends(require_admin),
):
    """
    NL → SQL → Answer pipeline with multi-turn session memory.
    Returns {sql, result_rows, answer, sentiment, session_id}.
    """
    client = _llm_client()
    session_id = body.session_id or str(uuid4())

    history = _get_history(session_id)

    # ── Step 1: Generate SQL ───────────────────────────────────────────────
    sql_prompt = _sql_prompt(body.question, history)

    try:
        sql_response = client.chat.completions.create(
            model=GROQ_MODEL,
            max_tokens=512,
            messages=[{"role": "user", "content": sql_prompt}],
            temperature=0.2,
        )
        raw_sql = sql_response.choices[0].message.content or ""
        sql = _extract_sql(raw_sql)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"SQL generation failed: {e}")

    if not _is_safe_select(sql):
        return {
            "sql": sql,
            "result_rows": [],
            "answer": "The generated query was not a safe SELECT statement and was rejected.",
            "sentiment": "neutral",
            "session_id": session_id,
        }

    # ── Step 2: Execute SQL ────────────────────────────────────────────────
    try:
        rows = _run_query(sql)
    except Exception as e:
        return {
            "sql": sql,
            "result_rows": [],
            "answer": f"Query execution failed: {str(e)}",
            "sentiment": "neutral",
            "session_id": session_id,
        }

    # ── Step 3: Generate answer + sentiment in one call ───────────────────
    answer_prompt = f"""Question: {body.question}

SQL used:
{sql}

Query results (first 20 rows shown):
{json.dumps(rows[:20], indent=2)}

Answer the question in 2-3 clear, plain-English sentences suitable for a business dashboard.
Then on a new line, output exactly: SENTIMENT: <positive|negative|neutral>
Do not include any other text after the SENTIMENT line."""

    try:
        answer_response = client.chat.completions.create(
            model=GROQ_MODEL,
            max_tokens=300,
            messages=[{"role": "user", "content": answer_prompt}],
            temperature=0.2,
        )
        full_answer = (answer_response.choices[0].message.content or "").strip()
    except Exception as e:
        full_answer = f"Could not generate answer: {e}\nSENTIMENT: neutral"

    # Parse answer + sentiment
    sentiment = "neutral"
    answer_text = full_answer
    if "SENTIMENT:" in full_answer:
        parts = full_answer.rsplit("SENTIMENT:", 1)
        answer_text = parts[0].strip()
        raw_sentiment = parts[1].strip().lower()
        if raw_sentiment in ("positive", "negative", "neutral"):
            sentiment = raw_sentiment

    _remember_turn(session_id, body.question, sql, answer_text)

    return {
        "sql": sql,
        "result_rows": rows,
        "answer": answer_text,
        "sentiment": sentiment,
        "session_id": session_id,
    }


@app.post("/query/stream")
@limiter.limit("10/minute")
async def nl_query_stream(
    request: Request,
    body: QueryRequest,
    current_user: User = Depends(require_admin),
):
    """
    Streaming version of /query.
    Streams the plain-English answer token-by-token via SSE.
    SQL is generated (non-streaming) first, then the answer is streamed.
    """
    client = _llm_client()
    session_id = body.session_id or str(uuid4())
    history = _get_history(session_id)

    # Step 1: Generate SQL (non-streaming for reliability)
    sql_prompt = _sql_prompt(body.question, history)

    try:
        sql_msg = client.chat.completions.create(
            model=GROQ_MODEL,
            max_tokens=512,
            messages=[{"role": "user", "content": sql_prompt}],
            temperature=0.2,
        )
        sql = _extract_sql(sql_msg.choices[0].message.content or "")
    except Exception as e:
        async def err_gen():
            yield f"data: {json.dumps({'error': str(e)})}\n\n"
        return StreamingResponse(err_gen(), media_type="text/event-stream")

    if not _is_safe_select(sql):
        async def reject_gen():
            yield f"data: {json.dumps({'sql': sql, 'error': 'unsafe query rejected'})}\n\n"
        return StreamingResponse(reject_gen(), media_type="text/event-stream")

    try:
        rows = _run_query(sql)
    except Exception as e:
        async def exec_err_gen():
            yield f"data: {json.dumps({'sql': sql, 'error': str(e)})}\n\n"
        return StreamingResponse(exec_err_gen(), media_type="text/event-stream")

    answer_prompt = f"""Question: {body.question}

SQL:
{sql}

Results:
{json.dumps(rows[:20], indent=2)}

Answer in 2-3 clear business-friendly sentences. Lead with the number or region/product name. Do not mention SQL."""

    async def token_stream():
        preview_rows = rows[:10]
        yield f"data: {json.dumps({'type': 'meta', 'sql': sql, 'row_count': len(rows), 'rows': preview_rows, 'session_id': session_id})}\n\n"
        answer_parts: list[str] = []
        try:
            stream = client.chat.completions.create(
                model=GROQ_MODEL,
                max_tokens=300,
                messages=[{"role": "user", "content": answer_prompt}],
                temperature=0.2,
                stream=True,
            )
            for chunk in stream:
                if not chunk.choices:
                    continue
                token = chunk.choices[0].delta.content
                if token:
                    answer_parts.append(token)
                    yield f"data: {json.dumps({'type': 'token', 'text': token})}\n\n"
            _remember_turn(session_id, body.question, sql, "".join(answer_parts))
            yield f"data: {json.dumps({'type': 'done'})}\n\n"
        except Exception as e:
            yield f"data: {json.dumps({'type': 'error', 'error': str(e)})}\n\n"

    return StreamingResponse(token_stream(), media_type="text/event-stream")


@app.get("/summary/weekly")
@limiter.limit("20/minute")
async def weekly_summary(request: Request, current_user: User = Depends(get_current_user)):
    """AI-generated executive summary, cached for 1 hour."""
    now = time.time()
    if _weekly_summary_cache.get("ts") and now - _weekly_summary_cache["ts"] < _CACHE_TTL:
        return _weekly_summary_cache["data"]

    engine = get_engine()
    metrics = {}

    with engine.connect() as conn:
        # The dataset is historical (Superstore, ends years ago), so "this week"
        # is anchored to the latest order_date in the data rather than the real
        # wall-clock date — otherwise every "last 7 days" query is always empty.
        latest_date = conn.execute(text("SELECT MAX(order_date) FROM sales")).scalar()

        # Last 7 days revenue
        row = conn.execute(
            text(
                """
                SELECT ROUND(SUM(sales)::numeric, 2) as revenue, COUNT(DISTINCT order_id) as orders
                FROM sales
                WHERE order_date >= :latest - INTERVAL '7 days'
                """
            ),
            {"latest": latest_date},
        ).mappings().first()
        metrics["last_7_days_revenue"] = float(row["revenue"] or 0)
        metrics["last_7_days_orders"] = row["orders"] or 0

        # Previous 7 days for comparison
        prev = conn.execute(
            text(
                """
                SELECT ROUND(SUM(sales)::numeric, 2) as revenue
                FROM sales
                WHERE order_date >= :latest - INTERVAL '14 days'
                  AND order_date < :latest - INTERVAL '7 days'
                """
            ),
            {"latest": latest_date},
        ).mappings().first()
        prev_rev = float(prev["revenue"] or 1)
        metrics["wow_growth_pct"] = round(
            (metrics["last_7_days_revenue"] - prev_rev) / prev_rev * 100, 1
        )

        # Top region this week
        top_region = conn.execute(
            text(
                """
                SELECT region, ROUND(SUM(sales)::numeric, 2) as rev
                FROM sales
                WHERE order_date >= :latest - INTERVAL '7 days'
                GROUP BY region ORDER BY rev DESC LIMIT 1
                """
            ),
            {"latest": latest_date},
        ).mappings().first()
        metrics["top_region"] = (
            {"region": top_region["region"], "rev": float(top_region["rev"])} if top_region else {}
        )

        # Top category this week
        top_cat = conn.execute(
            text(
                """
                SELECT category, ROUND(SUM(sales)::numeric, 2) as rev
                FROM sales
                WHERE order_date >= :latest - INTERVAL '7 days'
                GROUP BY category ORDER BY rev DESC LIMIT 1
                """
            ),
            {"latest": latest_date},
        ).mappings().first()
        metrics["top_category"] = (
            {"category": top_cat["category"], "rev": float(top_cat["rev"])} if top_cat else {}
        )

    # Weekly anomalies
    anomalies = get_weekly_anomalies()
    metrics["anomaly_count"] = len(anomalies)

    # Generate AI summary
    client = _llm_client()
    prompt = f"""You are a concise sales analyst. Write exactly 3 sentences as an executive summary of this week's sales data. Be specific with numbers.

Data:
{json.dumps(metrics, indent=2)}

Rules:
- Sentence 1: overall performance vs prior week
- Sentence 2: top performing area (region/category)
- Sentence 3: any notable anomaly or forward-looking insight
- No bullet points, no headers, just 3 sentences."""

    try:
        resp = client.chat.completions.create(
            model=GROQ_MODEL,
            max_tokens=200,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.2,
        )
        summary_text = (resp.choices[0].message.content or "").strip()
    except Exception as e:
        summary_text = f"Summary generation failed: {e}"

    result = {
        "summary": summary_text,
        "metrics": metrics,
        "anomalies": anomalies,
        "cached_at": now,
    }
    _weekly_summary_cache["ts"] = now
    _weekly_summary_cache["data"] = result
    return result


# ── Forecasting endpoints ─────────────────────────────────────────────────────
@app.get("/forecast/revenue")
@limiter.limit("10/minute")
async def revenue_forecast(
    request: Request,
    periods: int = 6,
    current_user: User = Depends(get_current_user),
):
    """Prophet-based revenue forecast for next N months."""
    if periods < 1 or periods > 24:
        raise HTTPException(status_code=400, detail="periods must be 1–24")
    return get_forecast(periods=periods)


@app.get("/forecast/anomalies")
@limiter.limit("20/minute")
async def anomaly_detection(
    request: Request,
    z_threshold: float = 2.0,
    current_user: User = Depends(get_current_user),
):
    """Z-score anomaly detection on monthly revenue."""
    return get_anomalies(z_threshold=z_threshold)


# ── Export ────────────────────────────────────────────────────────────────────
@app.get("/export/pdf")
@limiter.limit("5/minute")
async def export_pdf(request: Request, current_user: User = Depends(require_admin)):
    """Generate and return a PDF report."""
    summary_data = _weekly_summary_cache.get("data", {})
    weekly_text = summary_data.get("summary", None)
    try:
        pdf_bytes = generate_pdf_report(weekly_summary=weekly_text)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"PDF generation failed: {e}")
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="superstore_report.pdf"'},
    )


# ── Health ────────────────────────────────────────────────────────────────────
@app.get("/health")
async def health():
    db_ok = True
    try:
        engine = get_engine()
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:
        db_ok = False
    return {"status": "ok", "db": db_ok}
