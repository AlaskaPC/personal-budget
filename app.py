"""Flask-маршруты приложения «Копилка»."""

from __future__ import annotations

import csv
import hmac
import io
import os
import secrets
import sqlite3
from datetime import date
from pathlib import Path
from typing import Any

from flask import (
    Flask,
    abort,
    flash,
    make_response,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from budget import db
from budget.forms import (
    Form,
    current_month,
    format_amount_input,
    format_money,
    format_percent,
    month_label,
    parse_month,
    safe_csv_text,
    shift_month,
)

PROJECT_ROOT = Path(__file__).resolve().parent
DEFAULT_DATABASE = PROJECT_ROOT / "instance" / "budget.sqlite3"


def _month_or_default(raw: str | None) -> str:
    try:
        return parse_month(raw)
    except ValueError:
        return current_month()


def _safe_filter_category(raw: str | None) -> int | None:
    if not raw or raw == "all":
        return None
    if raw.isdigit():
        return int(raw)
    return None


def create_app(test_config: dict[str, Any] | None = None) -> Flask:
    app = Flask(__name__, instance_path=str(PROJECT_ROOT / "instance"))
    app.config.from_mapping(
        DATABASE=os.environ.get("BUDGET_DATABASE", str(DEFAULT_DATABASE)),
        SECRET_KEY=os.environ.get("BUDGET_SECRET_KEY") or secrets.token_hex(32),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Strict",
        MAX_CONTENT_LENGTH=64_000,
    )
    if test_config:
        app.config.update(test_config)

    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    app.teardown_appcontext(db.close)
    with app.app_context():
        db.initialize()

    app.jinja_env.filters.update(
        money=format_money,
        amount_input=format_amount_input,
        percent=format_percent,
        month_label=month_label,
    )

    @app.before_request
    def csrf_protect() -> None:
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(32)
        if request.method == "POST" and not app.config.get("WTF_CSRF_DISABLED", False):
            provided = request.form.get("csrf_token", "")
            expected = session.get("csrf_token", "")
            if not provided or not expected or not hmac.compare_digest(provided, expected):
                abort(400, description="Не удалось проверить запрос. Обновите страницу и повторите действие.")

    @app.context_processor
    def inject_template_values() -> dict[str, Any]:
        # Диапазон списка строится вокруг отображаемого месяца. Поэтому пользователь
        # может уходить назад или вперёд без фиксированного ограничения по датам:
        # после выбора месяца диапазон автоматически смещается вместе с ним.
        selected_month = _month_or_default(request.values.get("month"))
        month_options = [
            {"value": shift_month(selected_month, offset), "label": month_label(shift_month(selected_month, offset))}
            for offset in range(-120, 121)
        ]
        return {
            "csrf_token": session.get("csrf_token", ""),
            "current_year": date.today().year,
            "current_month_value": current_month(),
            "month_options": month_options,
        }

    def render_dashboard_page(month: str, *, errors: dict | None = None, values: dict | None = None, status: int = 200):
        data = db.build_month_data(month)
        return render_template(
            "dashboard.html",
            data=data,
            form_errors=errors or {},
            form_values=values or {},
            month_endpoint="dashboard",
        ), status

    def render_operations_page(
        month: str,
        *,
        kind: str = "all",
        category_filter: str = "all",
        errors: dict | None = None,
        values: dict | None = None,
        status: int = 200,
    ):
        category_id = _safe_filter_category(category_filter)
        rows = db.operation_list(month, kind=kind, category_id=category_id)
        return render_template(
            "operations.html",
            month=month,
            rows=rows,
            all_categories=db.categories(),
            kind=kind,
            category_filter=category_filter,
            month_data=db.build_month_data(month),
            form_errors=errors or {},
            form_values=values or {},
            month_endpoint="operations",
        ), status

    @app.cli.command("load-demo")
    def load_demo_command() -> None:
        """Однократно добавить три месяца учебных данных."""
        loaded = db.load_demo_data()
        print("Учебные данные загружены." if loaded else "Учебные данные уже загружались; повторно данные не добавлены.")

    @app.get("/")
    def dashboard():
        month = _month_or_default(request.args.get("month"))
        return render_dashboard_page(month)

    @app.post("/budget/save")
    def save_budget():
        form = Form(request.form)
        month = form.month("month") or current_month()
        planned_income = form.money("planned_income", allow_zero=True)
        limits: dict[int, int | None] = {}
        for category in db.categories():
            field = f"limit_{category['id']}"
            limits[int(category["id"])] = form.money(field, required=False, allow_zero=True)

        if form.errors:
            return render_dashboard_page(month, errors=form.errors, values=request.form.to_dict(), status=422)

        try:
            db.save_budget(month, int(planned_income or 0), limits)
        except sqlite3.Error:
            app.logger.exception("Budget save failed")
            flash("Не удалось сохранить бюджет. Данные не были изменены.", "error")
            return redirect(url_for("dashboard", month=month))

        data = db.build_month_data(month)
        if data["free_balance"] < 0:
            flash("Бюджет сохранён, но сумма лимитов превышает плановый доход. Свободный остаток отрицательный.", "warning")
        else:
            flash("Плановый доход и лимиты сохранены.", "success")
        return redirect(url_for("dashboard", month=month) + "#budget-editor")

    @app.post("/budget/copy")
    def copy_budget():
        try:
            month = parse_month(request.form.get("month"))
        except ValueError as error:
            flash(str(error), "error")
            return redirect(url_for("dashboard"))
        try:
            result = db.copy_previous_budget(month)
        except sqlite3.Error:
            app.logger.exception("Budget copy failed")
            flash("Не удалось скопировать бюджет. Данные не были изменены.", "error")
            return redirect(url_for("dashboard", month=month))

        messages = {
            "copied": ("Бюджет предыдущего месяца скопирован. Фактические операции не переносились.", "success"),
            "missing_source": ("За предыдущий месяц бюджет не найден.", "error"),
            "target_exists": ("Бюджет выбранного месяца уже существует. Он не был перезаписан.", "warning"),
        }
        message, category = messages[result]
        flash(message, category)
        return redirect(url_for("dashboard", month=month))

    @app.get("/operations")
    def operations():
        month = _month_or_default(request.args.get("month"))
        kind = request.args.get("kind", "all")
        if kind not in {"all", "income", "expense"}:
            kind = "all"
        category_filter = request.args.get("category", "all")
        if category_filter != "all" and _safe_filter_category(category_filter) is None:
            category_filter = "all"
        return render_operations_page(month, kind=kind, category_filter=category_filter)

    @app.post("/operations/add")
    def add_operation():
        form = Form(request.form)
        month = form.month("month") or current_month()
        kind = form.choice("kind", {"income", "expense"})
        operation_date = form.day("operation_date")
        amount = form.money("amount", allow_zero=False)
        comment = form.text("comment", required=False, max_length=500)
        category_id = None
        if kind == "expense":
            valid_categories = {int(row["id"]) for row in db.categories()}
            selected_category = form.choice("category_id", valid_categories)
            category_id = int(selected_category) if selected_category is not None else None
        elif kind == "income":
            # У доходов категория по техническому заданию не требуется.
            category_id = None

        if operation_date and operation_date[:7] != month:
            form.errors["operation_date"] = "Дата операции должна относиться к выбранному месяцу."

        if form.errors:
            return render_operations_page(
                month,
                errors=form.errors,
                values=request.form.to_dict(),
                status=422,
            )

        try:
            db.add_operation(operation_date, str(kind), int(amount), category_id, comment)
        except sqlite3.Error:
            app.logger.exception("Operation insert failed")
            flash("Не удалось сохранить операцию. Проверьте данные и повторите попытку.", "error")
            return redirect(url_for("operations", month=month))

        flash("Операция добавлена в журнал.", "success")
        return redirect(url_for("operations", month=month))

    @app.post("/operations/<int:operation_id>/delete")
    def delete_operation(operation_id: int):
        month = _month_or_default(request.form.get("month"))
        try:
            deleted = db.delete_operation(operation_id)
        except sqlite3.Error:
            app.logger.exception("Operation delete failed")
            flash("Не удалось удалить операцию.", "error")
        else:
            flash("Операция удалена." if deleted else "Операция уже отсутствует.", "success" if deleted else "warning")
        return redirect(url_for("operations", month=month))

    @app.get("/plan-fact")
    def plan_fact():
        month = _month_or_default(request.args.get("month"))
        return render_template("plan_fact.html", data=db.build_month_data(month), month_endpoint="plan_fact")

    @app.get("/export.csv")
    def export_csv():
        month = _month_or_default(request.args.get("month"))
        kind = request.args.get("kind", "all")
        if kind not in {"all", "income", "expense"}:
            kind = "all"
        category_id = _safe_filter_category(request.args.get("category"))
        rows = db.operation_list(month, kind=kind, category_id=category_id)

        output = io.StringIO(newline="")
        writer = csv.writer(output, delimiter=";", lineterminator="\n")
        writer.writerow(["Дата", "Тип операции", "Категория", "Сумма, руб.", "Комментарий"])
        for row in rows:
            writer.writerow([
                row["operation_date"],
                "Доход" if row["kind"] == "income" else "Расход",
                safe_csv_text(row["category_name"] or "Доход"),
                format_amount_input(row["amount_cents"]).replace(".", ","),
                safe_csv_text(row["comment"]),
            ])
        response = make_response("\ufeff" + output.getvalue())
        response.headers["Content-Type"] = "text/csv; charset=utf-8"
        response.headers["Content-Disposition"] = f'attachment; filename="budget_{month}.csv"'
        return response

    @app.errorhandler(400)
    @app.errorhandler(404)
    @app.errorhandler(413)
    def error_page(error):
        messages = {
            400: getattr(error, "description", "Некорректный запрос."),
            404: "Запрашиваемая страница или запись не найдена.",
            413: "Размер запроса слишком велик.",
        }
        return render_template("error.html", code=error.code, message=messages[error.code]), error.code

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
