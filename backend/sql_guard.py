"""
sql_guard.py — AST-based PostgreSQL read-only SQL validator using `sqlglot`.

Enforces defense-in-depth on top of the `pulse_readonly` DB role & statement_timeout:
  1. Parses the SQL strictly as PostgreSQL AST (not fragile regexes)
  2. Allows EXACTLY ONE statement
  3. Root statement must be a SELECT (including WITH ... SELECT CTEs)
  4. Rejects any DDL/DML/Copy/Command nodes anywhere in the tree
  5. Enforces a strict table allowlist (blocks `users`, `chat_turns`, `user_chat_state`,
     `pg_catalog`, `information_schema`, etc.)
"""

from __future__ import annotations

import sqlglot
from sqlglot import exp

ALLOWED_TABLES: frozenset[str] = frozenset(
    {
        "assets",
        "candles_1m",
        "candles_1h",
        "candles_1d",
        "anomalies",
        "forecasts",
        "stream_health",
    }
)

FORBIDDEN_NODES = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Drop,
    exp.Create,
    exp.Alter,
    exp.Command,
    exp.Merge,
    exp.Grant,
    exp.Revoke,
    exp.Copy,
    exp.TruncateTable,
)


def validate_readonly_sql(sql: str) -> tuple[bool, str]:
    """
    Validate LLM-generated SQL.
    Returns (is_safe, reason). If safe, reason == "ok".
    """
    if not sql or not sql.strip():
        return False, "Empty SQL query."

    try:
        statements = [s for s in sqlglot.parse(sql, read="postgres") if s is not None]
    except Exception as exc:
        return False, f"SQL parse error: {exc}"

    if len(statements) != 1:
        return False, "Exactly one SQL statement is allowed."

    stmt = statements[0]

    # Root must be a SELECT (or Union/Intersect/Except of SELECTs, which sqlglot represents as SetOperation)
    if not isinstance(stmt, (exp.Select, exp.Union, exp.Intersect, exp.Except)):
        return False, f"Only SELECT queries are allowed (got {type(stmt).__name__})."

    # Reject forbidden DDL/DML nodes anywhere in the AST
    for node in stmt.walk():
        if isinstance(node, FORBIDDEN_NODES):
            return False, f"Forbidden SQL operation: {type(node).__name__}."

    # Reject SELECT INTO (creates a table in Postgres)
    if stmt.find(exp.Into) is not None:
        return False, "SELECT INTO is not allowed."

    # Collect CTE alias names so we don't reject references to valid CTEs
    cte_names = {
        cte.alias_or_name.lower()
        for cte in stmt.find_all(exp.CTE)
        if cte.alias_or_name
    }

    # Check every referenced table against ALLOWED_TABLES
    for table in stmt.find_all(exp.Table):
        schema_name = (table.db or "").lower()
        table_name = (table.name or "").lower()
        if not table_name:
            continue
        if schema_name and schema_name not in ("public",):
            return False, f"Access to schema '{schema_name}' is not allowed."
        if table_name in cte_names:
            continue
        if table_name not in ALLOWED_TABLES:
            return False, (
                f"Table '{table_name}' is not allowed. "
                f"Allowed tables: {', '.join(sorted(ALLOWED_TABLES))}."
            )

    return True, "ok"


def is_safe_select(sql: str) -> bool:
    """Boolean convenience wrapper."""
    ok, _ = validate_readonly_sql(sql)
    return ok
