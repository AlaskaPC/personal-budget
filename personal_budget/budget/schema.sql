CREATE TABLE IF NOT EXISTS categories (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    sort_order INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS budgets (
    id INTEGER PRIMARY KEY,
    month TEXT NOT NULL UNIQUE CHECK(length(month) = 7),
    planned_income_cents INTEGER NOT NULL DEFAULT 0 CHECK(planned_income_cents >= 0)
);

CREATE TABLE IF NOT EXISTS limits (
    id INTEGER PRIMARY KEY,
    budget_id INTEGER NOT NULL REFERENCES budgets(id) ON DELETE CASCADE,
    category_id INTEGER NOT NULL REFERENCES categories(id),
    amount_cents INTEGER NOT NULL CHECK(amount_cents >= 0),
    UNIQUE(budget_id, category_id)
);

CREATE TABLE IF NOT EXISTS operations (
    id INTEGER PRIMARY KEY,
    operation_date TEXT NOT NULL CHECK(length(operation_date) = 10),
    kind TEXT NOT NULL CHECK(kind IN ('income', 'expense')),
    category_id INTEGER REFERENCES categories(id),
    amount_cents INTEGER NOT NULL CHECK(amount_cents > 0),
    comment TEXT NOT NULL DEFAULT '',
    demo_key TEXT UNIQUE,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK(
        (kind = 'income' AND category_id IS NULL)
        OR (kind = 'expense' AND category_id IS NOT NULL)
    )
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL DEFAULT '1'
);

CREATE INDEX IF NOT EXISTS idx_operations_date ON operations(operation_date);
CREATE INDEX IF NOT EXISTS idx_operations_kind_date ON operations(kind, operation_date);
CREATE INDEX IF NOT EXISTS idx_operations_category_date ON operations(category_id, operation_date);
CREATE INDEX IF NOT EXISTS idx_limits_budget ON limits(budget_id);
