"""
forecasting.py — Revenue forecasting (Prophet) and anomaly detection (Z-score).
Reads from the Postgres `sales` table (Neon/Supabase).
"""

from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import text

from db import get_engine


def _get_monthly_df() -> pd.DataFrame:
    """Pull monthly revenue from DB and return a clean DataFrame."""
    engine = get_engine()
    with engine.connect() as conn:
        df = pd.read_sql_query(
            text(
                """
                SELECT
                    to_char(order_date, 'YYYY-MM') AS month,
                    SUM(sales) AS revenue
                FROM sales
                WHERE order_date IS NOT NULL
                GROUP BY month
                ORDER BY month
                """
            ),
            conn,
        )
    df["month"] = pd.to_datetime(df["month"] + "-01")
    df = df.sort_values("month").reset_index(drop=True)
    return df


def get_forecast(periods: int = 6) -> dict[str, Any]:
    """
    Use Facebook Prophet to forecast monthly revenue.
    Returns historical actuals + forecast with 80% confidence intervals.
    """
    try:
        from prophet import Prophet  # lazy import — Prophet has heavy deps
    except ImportError:
        return {"error": "prophet not installed. Run: pip install prophet"}

    df = _get_monthly_df()
    if len(df) < 6:
        return {"error": "Not enough historical data for forecasting (need ≥ 6 months)."}

    prophet_df = df.rename(columns={"month": "ds", "revenue": "y"})

    model = Prophet(
        yearly_seasonality=True,
        weekly_seasonality=False,
        daily_seasonality=False,
        interval_width=0.80,
        changepoint_prior_scale=0.05,  # regularise — prevents overfitting on ~4yr dataset
    )
    model.fit(prophet_df)

    future = model.make_future_dataframe(periods=periods, freq="MS")
    forecast = model.predict(future)

    # Merge actuals onto forecast
    forecast = forecast[["ds", "yhat", "yhat_lower", "yhat_upper"]].copy()
    actuals_map = dict(zip(prophet_df["ds"], prophet_df["y"]))

    records = []
    for _, row in forecast.iterrows():
        records.append(
            {
                "month": row["ds"].strftime("%Y-%m"),
                "actual": round(actuals_map.get(row["ds"], None) or 0, 2) or None,
                "forecast": round(float(row["yhat"]), 2),
                "lower": round(float(row["yhat_lower"]), 2),
                "upper": round(float(row["yhat_upper"]), 2),
                "is_forecast": row["ds"] not in actuals_map,
            }
        )

    return {
        "periods_ahead": periods,
        "data": records,
    }


def get_anomalies(z_threshold: float = 2.0) -> dict[str, Any]:
    """
    Detect monthly revenue anomalies using Z-score.
    Flags months where revenue deviated > z_threshold standard deviations
    from the rolling 3-month mean.
    """
    df = _get_monthly_df()
    if len(df) < 4:
        return {"anomalies": [], "message": "Not enough data"}

    # Rolling stats (window=3, min 2 periods)
    df["rolling_mean"] = df["revenue"].rolling(window=3, min_periods=2).mean()
    df["rolling_std"] = df["revenue"].rolling(window=3, min_periods=2).std()

    # Avoid division by zero
    df["rolling_std"] = df["rolling_std"].replace(0, np.nan)
    df["z_score"] = (df["revenue"] - df["rolling_mean"]) / df["rolling_std"]

    anomalies = df[df["z_score"].abs() > z_threshold].copy()
    anomalies["direction"] = anomalies["z_score"].apply(
        lambda z: "spike" if z > 0 else "drop"
    )

    records = []
    for _, row in anomalies.iterrows():
        records.append(
            {
                "month": row["month"].strftime("%Y-%m"),
                "revenue": round(float(row["revenue"]), 2),
                "rolling_mean": round(float(row["rolling_mean"]), 2),
                "z_score": round(float(row["z_score"]), 3),
                "direction": row["direction"],
                "deviation_pct": round(
                    abs(row["revenue"] - row["rolling_mean"])
                    / row["rolling_mean"]
                    * 100,
                    1,
                ),
            }
        )

    return {
        "z_threshold": z_threshold,
        "total_months": len(df),
        "anomalies": records,
    }


def get_weekly_anomalies(z_threshold: float = 2.0) -> list[dict]:
    """Weekly granularity anomalies for the dashboard alert strip."""
    engine = get_engine()
    with engine.connect() as conn:
        df = pd.read_sql_query(
            text(
                """
                SELECT
                    to_char(order_date, 'IYYY-"W"IW') AS week,
                    SUM(sales) AS revenue
                FROM sales
                WHERE order_date IS NOT NULL
                GROUP BY week
                ORDER BY week
                """
            ),
            conn,
        )

    if len(df) < 5:
        return []

    mean = df["revenue"].mean()
    std = df["revenue"].std()
    if std == 0:
        return []

    df["z_score"] = (df["revenue"] - mean) / std
    anomalies = df[df["z_score"].abs() > z_threshold].tail(10)  # most recent 10

    return [
        {
            "week": row["week"],
            "revenue": round(float(row["revenue"]), 2),
            "z_score": round(float(row["z_score"]), 3),
            "direction": "spike" if row["z_score"] > 0 else "drop",
        }
        for _, row in anomalies.iterrows()
    ]
