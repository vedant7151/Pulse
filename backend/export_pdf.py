"""
export_pdf.py — Generate a Crypto Market Intelligence PDF report using ReportLab.
"""

from __future__ import annotations

import io
from datetime import datetime, timezone
from typing import Optional

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import (
    HRFlowable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from sqlalchemy import text

from db import get_engine


def _table_style() -> TableStyle:
    return TableStyle(
        [
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e40af")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 9),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.HexColor("#f8fafc"), colors.white]),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
            ("LEFTPADDING", (0, 0), (-1, -1), 7),
            ("RIGHTPADDING", (0, 0), (-1, -1), 7),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]
    )


def _fmt_price(v: float) -> str:
    if v >= 100:
        return f"${v:,.2f}"
    if v >= 1:
        return f"${v:,.4f}"
    return f"${v:.6f}"


def _fetch_report_data() -> dict:
    engine = get_engine()
    with engine.connect() as conn:
        # Latest 24h metrics per symbol from Coinbase 1h candles
        movers = conn.execute(
            text(
                """
                WITH recent AS (
                    SELECT symbol, bucket_ts, close, quote_volume,
                           ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY bucket_ts DESC) AS rn
                    FROM candles_1h
                    WHERE exchange = 'coinbase'
                ),
                latest AS (SELECT symbol, close AS price FROM recent WHERE rn = 1),
                prev24 AS (SELECT symbol, close AS prev_price FROM recent WHERE rn = 25),
                vol24 AS (
                    SELECT symbol, SUM(quote_volume) AS vol_24h
                    FROM recent WHERE rn <= 24 GROUP BY symbol
                )
                SELECT a.symbol, a.category, l.price,
                       CASE WHEN p.prev_price > 0
                            THEN ROUND(((l.price - p.prev_price) / p.prev_price * 100)::numeric, 2)
                            ELSE 0 END AS chg_24h,
                       ROUND(COALESCE(v.vol_24h, 0)::numeric, 2) AS vol_24h
                FROM assets a
                JOIN latest l ON l.symbol = a.symbol
                LEFT JOIN prev24 p ON p.symbol = a.symbol
                LEFT JOIN vol24 v ON v.symbol = a.symbol
                ORDER BY vol_24h DESC
                """
            )
        ).mappings().all()

        sectors = conn.execute(
            text(
                """
                WITH vol24 AS (
                    SELECT symbol, SUM(quote_volume) AS vol_24h
                    FROM candles_1h
                    WHERE exchange = 'coinbase'
                      AND bucket_ts >= (SELECT MAX(bucket_ts) - INTERVAL '24 hours' FROM candles_1h)
                    GROUP BY symbol
                )
                SELECT a.category, COUNT(*) AS pairs,
                       ROUND(COALESCE(SUM(v.vol_24h), 0)::numeric, 2) AS vol_24h
                FROM assets a
                LEFT JOIN vol24 v ON v.symbol = a.symbol
                GROUP BY a.category
                ORDER BY vol_24h DESC
                """
            )
        ).mappings().all()

        anomalies = conn.execute(
            text(
                """
                SELECT symbol, timeframe, metric, direction, z_score, bucket_ts
                FROM anomalies
                ORDER BY bucket_ts DESC, ABS(z_score) DESC
                LIMIT 8
                """
            )
        ).mappings().all()

    return {"movers": movers, "sectors": sectors, "anomalies": anomalies}


def generate_pdf_report(market_summary: Optional[str] = None) -> bytes:
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=1.8 * cm,
        leftMargin=1.8 * cm,
        topMargin=1.8 * cm,
        bottomMargin=1.8 * cm,
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "PulseTitle",
        parent=styles["Title"],
        fontSize=20,
        spaceAfter=6,
        textColor=colors.HexColor("#0f172a"),
    )
    heading_style = ParagraphStyle(
        "PulseHeading",
        parent=styles["Heading2"],
        fontSize=12,
        spaceAfter=4,
        textColor=colors.HexColor("#334155"),
    )
    body_style = styles["BodyText"]
    body_style.fontSize = 10

    data = _fetch_report_data()
    story = [
        Paragraph("Pulse — Crypto Market Intelligence Report", title_style),
        Paragraph(
            f"Generated: {datetime.now(timezone.utc).strftime('%B %d, %Y at %H:%M UTC')} · Coinbase & Kraken",
            styles["Normal"],
        ),
        HRFlowable(width="100%", thickness=1, color=colors.HexColor("#e2e8f0")),
        Spacer(1, 0.4 * cm),
    ]

    if market_summary:
        story.append(Paragraph("Executive Summary", heading_style))
        story.append(Paragraph(market_summary, body_style))
        story.append(Spacer(1, 0.4 * cm))

    # Top coins by 24h USD volume
    story.append(Paragraph("Top 12 Assets by 24h USD Volume (Coinbase)", heading_style))
    coin_rows = [["Symbol", "Sector", "Price", "24h %", "24h Volume (USD)"]]
    for r in data["movers"][:12]:
        chg = float(r["chg_24h"] or 0)
        coin_rows.append(
            [
                r["symbol"],
                r["category"],
                _fmt_price(float(r["price"])),
                f"{chg:+.2f}%",
                f"${float(r['vol_24h']):,.0f}",
            ]
        )
    t = Table(coin_rows, colWidths=[3 * cm, 3.2 * cm, 3.4 * cm, 2.4 * cm, 5 * cm])
    t.setStyle(_table_style())
    story.append(t)
    story.append(Spacer(1, 0.45 * cm))

    # Sector dominance
    story.append(Paragraph("Sector Dominance (24h USD Volume)", heading_style))
    sec_rows = [["Sector", "Pairs", "24h Volume (USD)"]]
    for s in data["sectors"]:
        sec_rows.append([s["category"], str(s["pairs"]), f"${float(s['vol_24h']):,.0f}"])
    st = Table(sec_rows, colWidths=[7 * cm, 3 * cm, 7 * cm])
    st.setStyle(_table_style())
    story.append(st)
    story.append(Spacer(1, 0.45 * cm))

    # Recent anomalies
    story.append(Paragraph("Recent Z-Score Anomalies", heading_style))
    anom_rows = [["Symbol", "TF", "Metric", "Direction", "Z-Score", "Timestamp (UTC)"]]
    for a in data["anomalies"]:
        anom_rows.append(
            [
                a["symbol"],
                a["timeframe"],
                a["metric"],
                a["direction"],
                f"{float(a['z_score']):+.2f}",
                a["bucket_ts"].strftime("%Y-%m-%d %H:%M"),
            ]
        )
    at = Table(anom_rows, colWidths=[2.6 * cm, 1.4 * cm, 2.8 * cm, 2.2 * cm, 2.2 * cm, 5.8 * cm])
    at.setStyle(_table_style())
    story.append(at)

    doc.build(story)
    return buffer.getvalue()
