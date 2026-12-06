"""Каноническая модель данных и DDL.

Это «согласованная модель»: схема, имена таблиц и колонок фиксированы и являются
контрактом для генератора, загрузчика, аналитики и отчётов. Менять имена можно
только здесь и согласованно во всех модулях.
"""

from __future__ import annotations

# Порядок важен: сначала родительские таблицы (FK), потом зависимые.
# Каждая CSV-таблица содержит колонку id ЯВНО — так проще сохранять FK и детерминизм.
TABLES: dict[str, list[str]] = {
    "systems": ["id", "name", "kind"],
    "users": ["id", "name", "department", "title", "branch", "manager_id", "status", "hire_date"],
    "accounts": ["id", "system_id", "user_id", "login", "status"],
    "entitlements": ["id", "system_id", "code", "name", "type", "criticality"],
    "assignments": ["id", "account_id", "entitlement_id", "granted_at", "source"],
    "usage_events": ["id", "account_id", "entitlement_id", "window_start", "count", "last_used_at"],
    "roles": ["id", "name", "description", "owner_id"],
    "role_assignments": ["id", "user_id", "role_id", "granted_at"],
    "exceptions": ["id", "user_id", "entitlement_id", "owner_id", "reason", "expires_at"],
    "sod_rules": ["id", "entitlement_a", "entitlement_b", "severity"],
    "reviews": ["id", "period", "reviewer_id", "decision", "decided_at"],
}

# Имя CSV-файла для каждой таблицы.
CSV_FILES: dict[str, str] = {
    "systems": "systems.csv",
    "users": "users.csv",
    "accounts": "accounts.csv",
    "entitlements": "entitlements.csv",
    "assignments": "assignments.csv",
    "usage_events": "usage_events.csv",
    "roles": "roles.csv",
    "role_assignments": "role_assignments.csv",
    "exceptions": "exceptions.csv",
    "sod_rules": "sod_rules.csv",
    "reviews": "reviews.csv",
}


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS systems (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    department TEXT NOT NULL,
    title TEXT NOT NULL,
    branch TEXT NOT NULL,
    manager_id INTEGER,
    status TEXT NOT NULL DEFAULT 'active',
    hire_date TEXT
);

CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY,
    system_id INTEGER NOT NULL REFERENCES systems(id),
    user_id INTEGER NOT NULL REFERENCES users(id),
    login TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    UNIQUE (system_id, login)
);

CREATE TABLE IF NOT EXISTS entitlements (
    id INTEGER PRIMARY KEY,
    system_id INTEGER NOT NULL REFERENCES systems(id),
    code TEXT NOT NULL,
    name TEXT NOT NULL,
    type TEXT,
    criticality TEXT,
    UNIQUE (system_id, code)
);

CREATE TABLE IF NOT EXISTS assignments (
    id INTEGER PRIMARY KEY,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    entitlement_id INTEGER NOT NULL REFERENCES entitlements(id),
    granted_at TEXT,
    source TEXT,
    UNIQUE (account_id, entitlement_id)
);

CREATE TABLE IF NOT EXISTS usage_events (
    id INTEGER PRIMARY KEY,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    entitlement_id INTEGER NOT NULL REFERENCES entitlements(id),
    window_start TEXT NOT NULL,
    count INTEGER NOT NULL DEFAULT 0,
    last_used_at TEXT
);

CREATE TABLE IF NOT EXISTS roles (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT,
    owner_id INTEGER REFERENCES users(id)
);

CREATE TABLE IF NOT EXISTS role_assignments (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    role_id INTEGER NOT NULL REFERENCES roles(id),
    granted_at TEXT
);

CREATE TABLE IF NOT EXISTS exceptions (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    entitlement_id INTEGER NOT NULL REFERENCES entitlements(id),
    owner_id INTEGER REFERENCES users(id),
    reason TEXT,
    expires_at TEXT
);

CREATE TABLE IF NOT EXISTS sod_rules (
    id INTEGER PRIMARY KEY,
    entitlement_a INTEGER NOT NULL REFERENCES entitlements(id),
    entitlement_b INTEGER NOT NULL REFERENCES entitlements(id),
    severity TEXT DEFAULT 'high'
);

CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY,
    period TEXT NOT NULL,
    reviewer_id INTEGER REFERENCES users(id),
    decision TEXT,
    decided_at TEXT
);

-- Индексы под реальные запросы аналитики и отчётов (кроме автоиндексов PK/UNIQUE).
CREATE INDEX IF NOT EXISTS idx_users_dept_title ON users(department, title);
CREATE INDEX IF NOT EXISTS idx_accounts_user ON accounts(user_id);
CREATE INDEX IF NOT EXISTS idx_accounts_system ON accounts(system_id);
CREATE INDEX IF NOT EXISTS idx_assignments_entitlement ON assignments(entitlement_id);
CREATE INDEX IF NOT EXISTS idx_usage_pair ON usage_events(account_id, entitlement_id);
CREATE INDEX IF NOT EXISTS idx_usage_entitlement ON usage_events(entitlement_id);
CREATE INDEX IF NOT EXISTS idx_role_assignments_user ON role_assignments(user_id);
CREATE INDEX IF NOT EXISTS idx_role_assignments_role ON role_assignments(role_id);
CREATE INDEX IF NOT EXISTS idx_exceptions_user ON exceptions(user_id);
CREATE INDEX IF NOT EXISTS idx_exceptions_entitlement ON exceptions(entitlement_id);
CREATE INDEX IF NOT EXISTS idx_sod_rules_a ON sod_rules(entitlement_a);
CREATE INDEX IF NOT EXISTS idx_sod_rules_b ON sod_rules(entitlement_b);
"""


# Бизнес-ключи, которые должны быть уникальны в CSV (проверяются при загрузке).
UNIQUE_KEYS: dict[str, tuple[str, ...]] = {
    "accounts": ("system_id", "login"),
    "entitlements": ("system_id", "code"),
    "assignments": ("account_id", "entitlement_id"),
}


# --- Константы/домены, общие для всех модулей -------------------------------

# Статусы пользователя и учётки.
USER_ACTIVE = "active"
USER_TERMINATED = "terminated"
ACCOUNT_ACTIVE = "active"
ACCOUNT_DISABLED = "disabled"

# Окно наблюдения для usage gap (12 месяцев), формат 'YYYY-MM' для window_start.
OBSERVATION_MONTHS = 12
