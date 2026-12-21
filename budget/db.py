"""Доступ к SQLite и запросы предметной области."""

from __future__ import annotations

import calendar
import json
import sqlite3
from datetime import date, datetime
from zoneinfo import ZoneInfo
from pathlib import Path

from flask import current_app, g

from .forms import (
    calculate_execution,
    calculate_free_balance,
    calculate_remaining,
    month_bounds,
    shift_month,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PALETTE = ("#796ce7", "#4db9ad", "#e8b36b", "#e58b9f", "#6eb58f", "#8298ce")


def connect() -> sqlite3.Connection:
    if "budget_db" not in g:
        connection = sqlite3.connect(current_app.config["DATABASE"], timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 10000")
        g.budget_db = connection
    return g.budget_db


def close(_error=None) -> None:
    connection = g.pop("budget_db", None)
    if connection is not None:
        connection.close()


def initialize() -> None:
    connection = connect()
    schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
    connection.executescript(schema)
    examples = json.loads((PROJECT_ROOT / "examples" / "budget.json").read_text(encoding="utf-8"))
    connection.executemany(
        "INSERT OR IGNORE INTO categories(name, sort_order) VALUES(?, ?)",
        [(item[1], index) for index, item in enumerate(examples["categories"], start=1)],
    )
    connection.commit()


def categories() -> list[sqlite3.Row]:
    return connect().execute("SELECT id, name, sort_order FROM categories ORDER BY sort_order, id").fetchall()


def month_budget(month: str):
    return connect().execute("SELECT * FROM budgets WHERE month = ?", (month,)).fetchone()


def budget_limits(budget_id: int) -> dict[int, int]:
    rows = connect().execute(
        "SELECT category_id, amount_cents FROM limits WHERE budget_id = ? ORDER BY category_id",
        (budget_id,),
    ).fetchall()
    return {int(row["category_id"]): int(row["amount_cents"]) for row in rows}


def operation_list(month: str, *, kind: str = "all", category_id: int | None = None):
    start, end = month_bounds(month)
    clauses = ["o.operation_date >= ?", "o.operation_date < ?"]
    values: list[object] = [start, end]
    if kind in {"income", "expense"}:
        clauses.append("o.kind = ?")
        values.append(kind)
    if category_id is not None:
        clauses.append("o.category_id = ?")
        values.append(category_id)
    query = """
        SELECT o.*, c.name AS category_name
        FROM operations o
        LEFT JOIN categories c ON c.id = o.category_id
        WHERE """ + " AND ".join(clauses) + " ORDER BY o.operation_date DESC, o.id DESC"
    return connect().execute(query, values).fetchall()


def save_budget(month: str, planned_income_cents: int, limits: dict[int, int | None]) -> None:
    connection = connect()
    with connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """INSERT INTO budgets(month, planned_income_cents) VALUES(?, ?)
               ON CONFLICT(month) DO UPDATE SET planned_income_cents = excluded.planned_income_cents""",
            (month, planned_income_cents),
        )
        budget_id = connection.execute("SELECT id FROM budgets WHERE month = ?", (month,)).fetchone()[0]
        for category_id, amount in limits.items():
            if amount is None:
                connection.execute(
                    "DELETE FROM limits WHERE budget_id = ? AND category_id = ?",
                    (budget_id, category_id),
                )
            else:
                connection.execute(
                    """INSERT INTO limits(budget_id, category_id, amount_cents) VALUES(?, ?, ?)
                       ON CONFLICT(budget_id, category_id)
                       DO UPDATE SET amount_cents = excluded.amount_cents""",
                    (budget_id, category_id, amount),
                )


def copy_previous_budget(target_month: str) -> str:
    """Скопировать план и лимиты; вернуть copied/missing_source/target_exists."""
    source_month = shift_month(target_month, -1)
    connection = connect()
    with connection:
        connection.execute("BEGIN IMMEDIATE")
        source = connection.execute("SELECT * FROM budgets WHERE month = ?", (source_month,)).fetchone()
        if source is None:
            return "missing_source"
        target = connection.execute("SELECT id FROM budgets WHERE month = ?", (target_month,)).fetchone()
        if target is not None:
            return "target_exists"
        cursor = connection.execute(
            "INSERT INTO budgets(month, planned_income_cents) VALUES(?, ?)",
            (target_month, source["planned_income_cents"]),
        )
        connection.execute(
            """INSERT INTO limits(budget_id, category_id, amount_cents)
               SELECT ?, category_id, amount_cents FROM limits WHERE budget_id = ?""",
            (cursor.lastrowid, source["id"]),
        )
    return "copied"


def add_operation(operation_date: str, kind: str, amount_cents: int, category_id: int | None, comment: str) -> int:
    cursor = connect().execute(
        """INSERT INTO operations(operation_date, kind, category_id, amount_cents, comment)
           VALUES(?, ?, ?, ?, ?)""",
        (operation_date, kind, category_id, amount_cents, comment),
    )
    connect().commit()
    return int(cursor.lastrowid)


def delete_operation(operation_id: int) -> bool:
    connection = connect()
    cursor = connection.execute("DELETE FROM operations WHERE id = ?", (operation_id,))
    connection.commit()
    return cursor.rowcount > 0


def build_month_data(month: str) -> dict:
    connection = connect()
    budget = month_budget(month)
    operations = operation_list(month)
    categories_rows = categories()

    income_fact = sum(int(row["amount_cents"]) for row in operations if row["kind"] == "income")
    expense_fact = sum(int(row["amount_cents"]) for row in operations if row["kind"] == "expense")
    spent_by_category: dict[int, int] = {}
    for row in operations:
        if row["kind"] == "expense" and row["category_id"] is not None:
            identifier = int(row["category_id"])
            spent_by_category[identifier] = spent_by_category.get(identifier, 0) + int(row["amount_cents"])

    limits = budget_limits(int(budget["id"])) if budget else {}
    limits_total = sum(limits.values())
    planned_income = int(budget["planned_income_cents"]) if budget else 0
    free_balance = calculate_free_balance(planned_income, limits_total)

    category_data = []
    for index, category in enumerate(categories_rows):
        identifier = int(category["id"])
        spent = spent_by_category.get(identifier, 0)
        limit = limits.get(identifier)
        if limit is None:
            remaining = None
            execution = None
            status, status_key, progress_value = "Лимит не задан", "muted", 0
        else:
            remaining = calculate_remaining(limit, spent)
            execution = calculate_execution(spent, limit)
            if limit == 0:
                status, status_key = "Нулевой лимит", "muted"
                progress_value = 100 if spent else 0
            elif remaining < 0:
                status, status_key = "Превышение", "danger"
                progress_value = min(100.0, float(execution or 0))
            elif execution is not None and execution >= 80:
                status, status_key = "Почти исчерпан", "warning"
                progress_value = min(100.0, float(execution))
            else:
                status, status_key = "В пределах", "success"
                progress_value = min(100.0, float(execution or 0))
        share = (spent / expense_fact * 100) if expense_fact else 0.0
        category_data.append({
            "id": identifier,
            "name": category["name"],
            "limit": limit,
            "spent": spent,
            "remaining": remaining,
            "execution": execution,
            "status": status,
            "status_key": status_key,
            "progress": progress_value,
            "share": share,
            "color_index": index + 1,
            "chart_color": PALETTE[index % len(PALETTE)],
        })

    donut_parts = []
    cursor = 0.0
    for item in category_data:
        if item["share"] > 0:
            next_cursor = min(100.0, cursor + item["share"])
            donut_parts.append(f"{item['chart_color']} {cursor:.2f}% {next_cursor:.2f}%")
            cursor = next_cursor
    if cursor < 100:
        donut_parts.append(f"#f0f1f6 {cursor:.2f}% 100%")
    donut_background = "conic-gradient(" + ", ".join(donut_parts) + ")" if donut_parts else "conic-gradient(#f0f1f6 0 100%)"

    return {
        "month": month,
        "budget": budget,
        "budget_exists": budget is not None,
        "planned_income": planned_income,
        "limits_total": limits_total,
        "free_balance": free_balance,
        "income_fact": income_fact,
        "expense_fact": expense_fact,
        "actual_balance": income_fact - expense_fact,
        "operations": operations,
        "operation_count": len(operations),
        "categories": category_data,
        "overrun_count": sum(1 for item in category_data if item["status_key"] == "danger"),
        "has_warning": budget is not None and free_balance < 0,
        "expense_share_rows": sorted(category_data, key=lambda item: item["spent"], reverse=True),
        "donut_background": donut_background,
    }


def load_demo_data(*, reference: date | None = None) -> bool:
    """Загрузить три месяца учебных данных один раз, не удаляя пользовательские записи."""
    connection = connect()
    data = json.loads((PROJECT_ROOT / "examples" / "budget.json").read_text(encoding="utf-8"))
    reference = reference or datetime.now(ZoneInfo("Europe/Moscow")).date()
    base_month = reference.strftime("%Y-%m")

    with connection:
        connection.execute("BEGIN IMMEDIATE")
        if connection.execute("SELECT 1 FROM settings WHERE key = 'demo_loaded'").fetchone():
            return False

        category_ids = {}
        for key, name in data["categories"]:
            row = connection.execute("SELECT id FROM categories WHERE name = ?", (name,)).fetchone()
            if row is None:
                cursor = connection.execute(
                    "INSERT INTO categories(name, sort_order) VALUES(?, ?)",
                    (name, len(category_ids) + 1),
                )
                category_ids[key] = int(cursor.lastrowid)
            else:
                category_ids[key] = int(row["id"])

        for item in data["budgets"]:
            month = shift_month(base_month, int(item["month_offset"]))
            connection.execute(
                "INSERT OR IGNORE INTO budgets(month, planned_income_cents) VALUES(?, ?)",
                (month, int(item["planned_income"])),
            )
            budget = connection.execute("SELECT id FROM budgets WHERE month = ?", (month,)).fetchone()
            budget_id = int(budget["id"])
            for key, amount in item["limits"].items():
                connection.execute(
                    """INSERT OR IGNORE INTO limits(budget_id, category_id, amount_cents)
                       VALUES(?, ?, ?)""",
                    (budget_id, category_ids[key], int(amount)),
                )

        for index, item in enumerate(data["operations"], start=1):
            month = shift_month(base_month, int(item["month_offset"]))
            year, month_number = (int(part) for part in month.split("-"))
            month_last_day = calendar.monthrange(year, month_number)[1]
            operation_day = date(year, month_number, min(int(item["day"]), month_last_day)).isoformat()
            category_key = item.get("category")
            connection.execute(
                """INSERT OR IGNORE INTO operations
                   (operation_date, kind, category_id, amount_cents, comment, demo_key)
                   VALUES(?, ?, ?, ?, ?, ?)""",
                (
                    operation_day,
                    item["kind"],
                    category_ids.get(category_key) if category_key else None,
                    int(item["amount"]),
                    item["comment"],
                    f"demo-{index}",
                ),
            )
        connection.execute("INSERT INTO settings(key, value) VALUES('demo_loaded', ?)", (base_month,))
    return True


def demo_status() -> dict[str, int | bool]:
    connection = connect()
    return {
        "loaded": connection.execute("SELECT 1 FROM settings WHERE key = 'demo_loaded'").fetchone() is not None,
        "categories": int(connection.execute("SELECT COUNT(*) FROM categories").fetchone()[0]),
        "operations": int(connection.execute("SELECT COUNT(*) FROM operations WHERE demo_key IS NOT NULL").fetchone()[0]),
        "budgets": int(connection.execute("SELECT COUNT(*) FROM budgets").fetchone()[0]),
    }
