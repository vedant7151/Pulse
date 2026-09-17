"""
export_pdf.py — Generate a PDF summary report using ReportLab.
Keeps formatting simple so it works with the free reportlab version.
"""

import io
from datetime import datetime
from typing import Optional

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
    HRFlowable,
)
from sqlalchemy import text

from db import get_engine


def _fetch_top_products(limit: int = 10) -> list[tuple]:
    engine = get_engine()
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT product_name, ROUND(SUM(sales)::numeric, 2) as total_sales
                FROM sales
                GROUP BY product_name
                ORDER BY total_sales DESC
                LIMIT :limit
                """
            ),
            {"limit": limit},
        ).all()
    return [tuple(r) for r in rows]


def _fetch_region_breakdown() -> list[tuple]:
    engine = get_engine()
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT region, ROUND(SUM(sales)::numeric, 2) as total_sales
                FROM sales
                GROUP BY region
                ORDER BY total_sales DESC
                """
            )
        ).all()
    return [tuple(r) for r in rows]


def _fetch_summary_stats() -> dict:
    engine = get_engine()
    with engine.connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT
                    ROUND(SUM(sales)::numeric, 2) as total_revenue,
                    COUNT(DISTINCT order_id) as total_orders,
                    COUNT(DISTINCT customer_id) as total_customers,
                    ROUND(AVG(sales)::numeric, 2) as avg_order_value
                FROM sales
                """
            )
        ).first()
    return {
        "total_revenue": row[0],
        "total_orders": row[1],
        "total_customers": row[2],
        "avg_order_value": row[3],
    }


def generate_pdf_report(weekly_summary: Optional[str] = None) -> bytes:
    """Generate a PDF report and return it as bytes."""
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=2 * cm,
        leftMargin=2 * cm,
        topMargin=2 * cm,
        bottomMargin=2 * cm,
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "Title",
        parent=styles["Title"],
        fontSize=20,
        spaceAfter=6,
        textColor=colors.HexColor("#1e293b"),
    )
    heading_style = ParagraphStyle(
        "Heading2Custom",
        parent=styles["Heading2"],
        fontSize=13,
        spaceAfter=4,
        textColor=colors.HexColor("#334155"),
    )
    body_style = styles["BodyText"]
    body_style.fontSize = 10

    story = []

    # --- Title ---
    story.append(Paragraph("Superstore Sales Intelligence Report", title_style))
    story.append(
        Paragraph(
            f"Generated: {datetime.now().strftime('%B %d, %Y at %H:%M')}",
            styles["Normal"],
        )
    )
    story.append(HRFlowable(width="100%", thickness=1, color=colors.HexColor("#e2e8f0")))
    story.append(Spacer(1, 0.4 * cm))

    # --- Executive Summary ---
    if weekly_summary:
        story.append(Paragraph("Executive Summary", heading_style))
        story.append(Paragraph(weekly_summary, body_style))
        story.append(Spacer(1, 0.5 * cm))

    # --- Key Metrics ---
    stats = _fetch_summary_stats()
    story.append(Paragraph("Key Metrics (All Time)", heading_style))
    metrics_data = [
        ["Metric", "Value"],
        ["Total Revenue", f"${stats['total_revenue']:,.2f}"],
        ["Total Orders", f"{stats['total_orders']:,}"],
        ["Unique Customers", f"{stats['total_customers']:,}"],
        ["Avg Order Value", f"${stats['avg_order_value']:,.2f}"],
    ]
    metrics_table = Table(metrics_data, colWidths=[8 * cm, 8 * cm])
    metrics_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e40af")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 10),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.HexColor("#f8fafc"), colors.white]),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(metrics_table)
    story.append(Spacer(1, 0.5 * cm))

    # --- Region Breakdown ---
    story.append(Paragraph("Sales by Region", heading_style))
    region_rows = _fetch_region_breakdown()
    region_data = [["Region", "Total Sales"]] + [
        [r[0], f"${r[1]:,.2f}"] for r in region_rows
    ]
    region_table = Table(region_data, colWidths=[8 * cm, 8 * cm])
    region_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e40af")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 10),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.HexColor("#f8fafc"), colors.white]),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(region_table)
    story.append(Spacer(1, 0.5 * cm))

    # --- Top Products ---
    story.append(Paragraph("Top 10 Products by Revenue", heading_style))
    product_rows = _fetch_top_products(10)
    product_data = [["#", "Product Name", "Total Sales"]] + [
        [str(i + 1), r[0][:55] + ("…" if len(r[0]) > 55 else ""), f"${r[1]:,.2f}"]
        for i, r in enumerate(product_rows)
    ]
    product_table = Table(product_data, colWidths=[1 * cm, 11 * cm, 5 * cm])
    product_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e40af")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.HexColor("#f8fafc"), colors.white]),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(product_table)

    doc.build(story)
    return buffer.getvalue()
