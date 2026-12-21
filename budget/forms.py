"""Проверка пользовательского ввода и денежные расчёты."""

from __future__ import annotations

import re
from datetime import date, datetime
from zoneinfo import ZoneInfo
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

MONTH_PATTERN = re.compile(r"^(19|20|21)\d{2}-(0[1-9]|1[0-2])$")


def parse_month(value: str | None) -> str:
    """Проверить и вернуть месяц в формате YYYY-MM."""
    value = (value or "").strip()
    if not MONTH_PATTERN.fullmatch(value):
        raise ValueError("Выберите корректный месяц.")
    year, month = (int(part) for part in value.split("-"))
    date(year, month, 1)
    return value


def current_month() -> str:
    return datetime.now(ZoneInfo("Europe/Moscow")).strftime("%Y-%m")


def shift_month(month: str, offset: int) -> str:
    year, number = (int(part) for part in month.split("-"))
    index = year * 12 + number - 1 + offset
    shifted_year, shifted_month = divmod(index, 12)
    return f"{shifted_year:04d}-{shifted_month + 1:02d}"


def previous_month(month: str) -> str:
    return shift_month(month, -1)


def month_bounds(month: str) -> tuple[str, str]:
    """Вернуть включительное начало и исключительную верхнюю границу месяца."""
    month = parse_month(month)
    start = f"{month}-01"
    end = f"{shift_month(month, 1)}-01"
    return start, end


def parse_money_to_cents(raw: str | None, *, allow_zero: bool = True) -> int:
    """Преобразовать денежную сумму в копейки без использования float."""
    cleaned = (raw or "").strip().replace("\u00a0", "").replace(" ", "").replace(",", ".")
    if not cleaned:
        raise ValueError("Заполните сумму.")
    if len(cleaned) > 18:
        raise ValueError("Сумма слишком большая.")
    try:
        amount = Decimal(cleaned)
    except InvalidOperation as error:
        raise ValueError("Введите корректную сумму, например 1250,50.") from error
    if not amount.is_finite():
        raise ValueError("Сумма должна быть конечным числом.")
    if amount < 0 or (not allow_zero and amount == 0):
        message = "Сумма должна быть больше нуля." if not allow_zero else "Сумма не может быть отрицательной."
        raise ValueError(message)
    cents = amount * 100
    if cents != cents.to_integral_value():
        raise ValueError("Укажите не более двух знаков после запятой.")
    if cents > Decimal("999999999999999999"):
        raise ValueError("Сумма слишком большая.")
    return int(cents)


def format_money(cents: int | None) -> str:
    if cents is None:
        return "—"
    amount = Decimal(int(cents)) / Decimal(100)
    whole, fractional = f"{amount:.2f}".split(".")
    return f"{int(whole):,}".replace(",", " ") + f",{fractional} ₽"


def format_amount_input(cents: int | None) -> str:
    if cents is None:
        return ""
    return f"{Decimal(int(cents)) / Decimal(100):.2f}"


def calculate_remaining(limit_cents: int, expense_cents: int) -> int:
    return int(limit_cents) - int(expense_cents)


def calculate_execution(expense_cents: int, limit_cents: int) -> Decimal | None:
    if int(limit_cents) == 0:
        return None
    return Decimal(int(expense_cents)) * Decimal(100) / Decimal(int(limit_cents))


def calculate_free_balance(income_cents: int, limits_total_cents: int) -> int:
    return int(income_cents) - int(limits_total_cents)


def format_percent(value: Decimal | int | float | None) -> str:
    if value is None:
        return "—"
    number = Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"{number:.2f}".replace(".", ",") + "%"


def safe_csv_text(value: str | None) -> str:
    """Защитить текстовые CSV-поля от формул табличных редакторов."""
    text = value or ""
    probe = text.lstrip()
    if probe.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + text
    return text


def month_label(value: str) -> str:
    names = (
        "Январь", "Февраль", "Март", "Апрель", "Май", "Июнь",
        "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь",
    )
    year, month = value.split("-")
    return f"{names[int(month) - 1]} {year}"


class Form:
    """Небольшой валидатор форм без дополнительных библиотек."""

    def __init__(self, values):
        self.values = values
        self.errors: dict[str, str] = {}

    def text(self, key: str, *, required: bool = True, max_length: int = 500) -> str:
        value = (self.values.get(key) or "").strip()
        if required and not value:
            self.errors[key] = "Заполните это поле."
        elif len(value) > max_length:
            self.errors[key] = f"Максимальная длина — {max_length} символов."
        return value

    def money(self, key: str, *, required: bool = True, allow_zero: bool = True) -> int | None:
        raw = (self.values.get(key) or "").strip()
        if not raw and not required:
            return None
        try:
            return parse_money_to_cents(raw, allow_zero=allow_zero)
        except ValueError as error:
            self.errors[key] = str(error)
            return None

    def day(self, key: str) -> str | None:
        value = (self.values.get(key) or "").strip()
        try:
            parsed = date.fromisoformat(value)
            if parsed.isoformat() == value:
                return value
        except ValueError:
            pass
        self.errors[key] = "Укажите корректную дату."
        return None

    def month(self, key: str) -> str | None:
        try:
            return parse_month(self.values.get(key))
        except ValueError as error:
            self.errors[key] = str(error)
            return None

    def choice(self, key: str, options: set[int] | set[str], *, required: bool = True) -> int | str | None:
        raw = (self.values.get(key) or "").strip()
        if not raw and not required:
            return None
        candidate: int | str = int(raw) if raw.isdigit() else raw
        if candidate not in options:
            self.errors[key] = "Выберите значение из списка."
            return None
        return candidate
