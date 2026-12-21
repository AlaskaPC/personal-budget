from __future__ import annotations

import csv
import io
import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path

from app import create_app
from budget import db
from budget.forms import (
    calculate_execution,
    calculate_free_balance,
    calculate_remaining,
    parse_money_to_cents,
)


class BudgetCalculationTests(unittest.TestCase):
    def test_acceptance_calculations(self):
        limit = 1_000_000  # 10 000,00 ₽
        expense = 1_200_000  # 12 000,00 ₽
        self.assertEqual(calculate_remaining(limit, expense), -200_000)
        self.assertEqual(calculate_execution(expense, limit), 120)
        self.assertIsNone(calculate_execution(500, 0))
        self.assertEqual(calculate_free_balance(5_000_000, 4_000_000), 1_000_000)

    def test_decimal_input_uses_integer_kopecks(self):
        self.assertEqual(parse_money_to_cents("1250,75"), 125075)
        self.assertEqual(parse_money_to_cents("0"), 0)
        with self.assertRaises(ValueError):
            parse_money_to_cents("12.345")
        with self.assertRaises(ValueError):
            parse_money_to_cents("-1")


class BudgetApplicationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.database = Path(self.temp.name) / "test.sqlite3"
        self.app = create_app({
            "TESTING": True,
            "DATABASE": str(self.database),
            "SECRET_KEY": "test-secret",
            "WTF_CSRF_DISABLED": True,
        })
        self.client = self.app.test_client()

    def tearDown(self):
        self.temp.cleanup()

    def _categories(self):
        with self.app.app_context():
            return db.categories()

    def _post(self, url, data):
        return self.client.post(url, data=data, follow_redirects=False)

    def test_save_budget_and_expense_plan_fact(self):
        categories = self._categories()
        ids = {row["name"]: row["id"] for row in categories}
        response = self._post("/budget/save", {
            "month": "2026-12",
            "planned_income": "50000.00",
            f"limit_{ids['Продукты']}": "10000.00",
            f"limit_{ids['Транспорт']}": "5000.00",
            f"limit_{ids['Жильё']}": "18000.00",
            f"limit_{ids['Развлечения']}": "0",
            f"limit_{ids['Покупки']}": "7000.00",
            # Health is intentionally left without a limit.
        })
        self.assertEqual(response.status_code, 302)

        with self.app.app_context():
            food_id = ids["Продукты"]
            db.add_operation("2026-12-03", "expense", 1_200_000, food_id, "Тест превышения")
            report = db.build_month_data("2026-12")
            food = next(item for item in report["categories"] if item["id"] == food_id)
            self.assertEqual(report["free_balance"], 1_000_000)
            self.assertEqual(food["remaining"], -200_000)
            self.assertEqual(food["execution"], 120)
            self.assertEqual(food["status"], "Превышение")

    def test_copy_budget_does_not_copy_operations(self):
        categories = self._categories()
        category_id = categories[0]["id"]
        with self.app.app_context():
            db.save_budget("2026-11", 5_000_000, {category_id: 1_000_000})
            db.add_operation("2026-11-05", "expense", 50000, category_id, "В исходном месяце")

        response = self._post("/budget/copy", {"month": "2026-12"})
        self.assertEqual(response.status_code, 302)
        with self.app.app_context():
            copied = db.month_budget("2026-12")
            self.assertIsNotNone(copied)
            self.assertEqual(copied["planned_income_cents"], 5_000_000)
            self.assertEqual(db.budget_limits(copied["id"]), {category_id: 1_000_000})
            self.assertEqual(db.operation_list("2026-12"), [])

    def test_copy_does_not_overwrite_existing_target(self):
        with self.app.app_context():
            db.save_budget("2026-11", 4_000_000, {})
            db.save_budget("2026-12", 3_000_000, {})
            self.assertEqual(db.copy_previous_budget("2026-12"), "target_exists")
            self.assertEqual(db.month_budget("2026-12")["planned_income_cents"], 3_000_000)

    def test_limit_pair_is_unique_in_database(self):
        category_id = self._categories()[0]["id"]
        with self.app.app_context():
            db.save_budget("2026-12", 5_000_000, {category_id: 100_000})
            budget = db.month_budget("2026-12")
            with self.assertRaises(sqlite3.IntegrityError):
                db.connect().execute(
                    "INSERT INTO limits(budget_id, category_id, amount_cents) VALUES(?, ?, ?)",
                    (budget["id"], category_id, 200_000),
                )
            db.connect().rollback()
            # The unique constraint is enforced by SQLite, not only the UI.

    def test_invalid_budget_input_does_not_change_existing_data(self):
        with self.app.app_context():
            db.save_budget("2026-12", 5_000_000, {})
        response = self._post("/budget/save", {"month": "2026-12", "planned_income": "-10"})
        self.assertEqual(response.status_code, 422)
        with self.app.app_context():
            self.assertEqual(db.month_budget("2026-12")["planned_income_cents"], 5_000_000)
        self.assertIn("Сумма не может быть отрицательной", response.get_data(as_text=True))

    def test_csrf_is_required_for_post(self):
        response = self.client.post("/budget/copy", data={"month": "2026-12"})
        self.assertEqual(response.status_code, 400)

    def test_demo_data_contains_three_months_and_is_idempotent(self):
        with self.app.app_context():
            self.assertTrue(db.load_demo_data(reference=date(2026, 12, 11)))
            self.assertFalse(db.load_demo_data(reference=date(2026, 12, 11)))
            status = db.demo_status()
            self.assertEqual(status["categories"], 6)
            self.assertEqual(status["operations"], 30)
            self.assertEqual(status["budgets"], 3)
            months = {
                row[0][:7]
                for row in db.connect().execute(
                    "SELECT DISTINCT operation_date FROM operations WHERE demo_key IS NOT NULL"
                ).fetchall()
            }
            self.assertEqual(months, {"2026-10", "2026-11", "2026-12"})

    def test_csv_uses_filters_and_formula_protection(self):
        categories = self._categories()
        food_id = next(row["id"] for row in categories if row["name"] == "Продукты")
        with self.app.app_context():
            db.add_operation("2026-12-03", "expense", 15000, food_id, "=HYPERLINK(\"bad\")")
            db.add_operation("2026-12-04", "income", 50000, None, "Обычный доход")
        response = self.client.get(f"/export.csv?month=2026-12&kind=expense&category={food_id}")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn("Дата;Тип операции;Категория;Сумма, руб.;Комментарий", body)
        self.assertIn("'=HYPERLINK", body)
        self.assertNotIn("Обычный доход", body)


    def test_demo_covers_overrun_zero_and_missing_limit(self):
        with self.app.app_context():
            db.load_demo_data(reference=date(2026, 12, 11))
            report = db.build_month_data("2026-12")
            by_name = {item["name"]: item for item in report["categories"]}
            self.assertEqual(by_name["Продукты"]["limit"], 1_000_000)
            self.assertEqual(by_name["Продукты"]["spent"], 1_200_000)
            self.assertEqual(by_name["Продукты"]["remaining"], -200_000)
            self.assertEqual(by_name["Продукты"]["execution"], 120)
            self.assertEqual(by_name["Развлечения"]["limit"], 0)
            self.assertIsNone(by_name["Развлечения"]["execution"])
            self.assertEqual(by_name["Развлечения"]["status"], "Нулевой лимит")
            self.assertIsNone(by_name["Здоровье"]["limit"])
            self.assertEqual(by_name["Здоровье"]["status"], "Лимит не задан")

    def test_records_survive_application_recreation(self):
        category_id = self._categories()[0]["id"]
        with self.app.app_context():
            db.save_budget("2026-12", 5_000_000, {category_id: 1_000_000})
            db.add_operation("2026-12-05", "expense", 25000, category_id, "Сохраняемая запись")
            db.close()
        second_app = create_app({
            "TESTING": True,
            "DATABASE": str(self.database),
            "SECRET_KEY": "test-secret-2",
            "WTF_CSRF_DISABLED": True,
        })
        with second_app.app_context():
            report = db.build_month_data("2026-12")
            self.assertEqual(report["planned_income"], 5_000_000)
            self.assertEqual(report["expense_fact"], 25_000)
            self.assertEqual(report["operation_count"], 1)

    def test_dashboard_and_reports_render(self):
        self.assertEqual(self.client.get("/?month=2026-12").status_code, 200)
        self.assertEqual(self.client.get("/operations?month=2026-12").status_code, 200)
        self.assertEqual(self.client.get("/plan-fact?month=2026-12").status_code, 200)


if __name__ == "__main__":
    unittest.main()
