PRAGMA foreign_keys = ON;
PRAGMA recursive_triggers = ON;

CREATE TABLE users (
    id INTEGER PRIMARY KEY,
    display_name TEXT NOT NULL CHECK (length(trim(display_name)) > 0),
    currency_code TEXT NOT NULL DEFAULT 'INR' CHECK (currency_code = 'INR'),
    time_zone TEXT NOT NULL DEFAULT 'Asia/Kolkata',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    archived_at TEXT
) STRICT;

CREATE TABLE accounts (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL,
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    name_key TEXT NOT NULL CHECK (length(name_key) > 0),
    kind TEXT NOT NULL CHECK (kind IN ('cash', 'bank', 'other')),
    opening_balance_minor INTEGER NOT NULL DEFAULT 0,
    opening_date TEXT NOT NULL
        CHECK (opening_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    archived_at TEXT,
    UNIQUE (user_id, id),
    UNIQUE (user_id, name_key),
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE RESTRICT
) STRICT;

CREATE TABLE categories (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL,
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    name_key TEXT NOT NULL CHECK (length(name_key) > 0),
    kind TEXT NOT NULL CHECK (kind IN ('income', 'expense')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    archived_at TEXT,
    UNIQUE (user_id, id, kind),
    UNIQUE (user_id, kind, name_key),
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE RESTRICT
) STRICT;

CREATE TABLE transactions (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('income', 'expense', 'transfer')),
    account_id INTEGER NOT NULL,
    destination_account_id INTEGER,
    category_id INTEGER,
    amount_minor INTEGER NOT NULL CHECK (amount_minor > 0),
    transaction_date TEXT NOT NULL
        CHECK (transaction_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    occurred_at_utc TEXT,
    description TEXT NOT NULL CHECK (length(trim(description)) > 0),
    note TEXT,
    idempotency_key TEXT CHECK (idempotency_key IS NULL OR length(trim(idempotency_key)) > 0),
    revision INTEGER NOT NULL DEFAULT 1 CHECK (revision >= 1),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    voided_at TEXT,
    change_actor_kind TEXT NOT NULL
        CHECK (change_actor_kind IN ('local_profile', 'authenticated_user', 'system')),
    change_actor_ref TEXT NOT NULL CHECK (length(trim(change_actor_ref)) > 0),
    UNIQUE (user_id, id),
    UNIQUE (user_id, idempotency_key),
    CHECK (
        (kind IN ('income', 'expense') AND category_id IS NOT NULL AND destination_account_id IS NULL)
        OR (kind = 'transfer' AND category_id IS NULL AND destination_account_id IS NOT NULL
            AND destination_account_id <> account_id)
    ),
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE RESTRICT,
    FOREIGN KEY (user_id, account_id) REFERENCES accounts(user_id, id) ON DELETE RESTRICT,
    FOREIGN KEY (user_id, destination_account_id) REFERENCES accounts(user_id, id) ON DELETE RESTRICT,
    FOREIGN KEY (user_id, category_id, kind) REFERENCES categories(user_id, id, kind) ON DELETE RESTRICT
) STRICT;

CREATE TABLE budgets (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL,
    month_start TEXT NOT NULL CHECK (month_start GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-01'),
    category_id INTEGER,
    category_kind TEXT NOT NULL DEFAULT 'expense' CHECK (category_kind = 'expense'),
    limit_minor INTEGER NOT NULL CHECK (limit_minor >= 0),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    archived_at TEXT,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE RESTRICT,
    FOREIGN KEY (user_id, category_id, category_kind) REFERENCES categories(user_id, id, kind) ON DELETE RESTRICT
) STRICT;

CREATE TABLE transaction_audit_logs (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL,
    transaction_id INTEGER NOT NULL,
    revision INTEGER NOT NULL CHECK (revision >= 1),
    action TEXT NOT NULL CHECK (action IN ('CREATE', 'UPDATE', 'VOID')),
    previous_values TEXT,
    new_values TEXT NOT NULL,
    changed_at TEXT NOT NULL,
    actor_kind TEXT NOT NULL CHECK (actor_kind IN ('local_profile', 'authenticated_user', 'system')),
    actor_ref TEXT NOT NULL CHECK (length(trim(actor_ref)) > 0),
    CHECK (CASE WHEN json_valid(new_values) THEN json_type(new_values) = 'object' ELSE 0 END),
    CHECK (
        (action = 'CREATE' AND revision = 1 AND previous_values IS NULL)
        OR (action IN ('UPDATE', 'VOID') AND revision > 1
            AND CASE WHEN json_valid(previous_values) THEN json_type(previous_values) = 'object' ELSE 0 END)
    ),
    UNIQUE (user_id, transaction_id, revision),
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE RESTRICT,
    FOREIGN KEY (user_id, transaction_id) REFERENCES transactions(user_id, id) ON DELETE RESTRICT
) STRICT;

CREATE UNIQUE INDEX budgets_active_overall ON budgets(user_id, month_start)
    WHERE archived_at IS NULL AND category_id IS NULL;
CREATE UNIQUE INDEX budgets_active_category ON budgets(user_id, month_start, category_id)
    WHERE archived_at IS NULL AND category_id IS NOT NULL;
CREATE INDEX budgets_user_month ON budgets(user_id, month_start);
CREATE INDEX budgets_category_fk ON budgets(user_id, category_id, category_kind);
CREATE INDEX transactions_user_date ON transactions(user_id, transaction_date);
CREATE INDEX transactions_source_date ON transactions(user_id, account_id, transaction_date);
CREATE INDEX transactions_destination_date ON transactions(user_id, destination_account_id, transaction_date);
CREATE INDEX transactions_category_date ON transactions(user_id, category_id, kind, transaction_date);
CREATE INDEX audit_user_changed ON transaction_audit_logs(user_id, changed_at, id);

CREATE TRIGGER transactions_initial_revision
BEFORE INSERT ON transactions
WHEN NEW.revision <> 1 OR NEW.voided_at IS NOT NULL
BEGIN
    SELECT RAISE(ABORT, 'A new transaction must start active at revision 1');
END;

CREATE TRIGGER transactions_guard_update
BEFORE UPDATE ON transactions
WHEN NEW.id <> OLD.id OR NEW.user_id <> OLD.user_id
    OR NEW.created_at <> OLD.created_at
    OR NEW.idempotency_key IS NOT OLD.idempotency_key
    OR OLD.voided_at IS NOT NULL
    OR NEW.revision <> OLD.revision + 1
    OR (NEW.voided_at IS NOT NULL AND (
        NEW.voided_at <> NEW.updated_at
        OR NEW.kind <> OLD.kind
        OR NEW.account_id <> OLD.account_id
        OR NEW.destination_account_id IS NOT OLD.destination_account_id
        OR NEW.category_id IS NOT OLD.category_id
        OR NEW.amount_minor <> OLD.amount_minor
        OR NEW.transaction_date <> OLD.transaction_date
        OR NEW.occurred_at_utc IS NOT OLD.occurred_at_utc
        OR NEW.description <> OLD.description
        OR NEW.note IS NOT OLD.note
    ))
BEGIN
    SELECT RAISE(ABORT, 'Invalid transaction revision, ownership change, or void');
END;

CREATE TRIGGER transactions_prevent_delete
BEFORE DELETE ON transactions
BEGIN
    SELECT RAISE(ABORT, 'Void this transaction instead');
END;

CREATE TRIGGER transaction_audit_logs_prevent_update
BEFORE UPDATE ON transaction_audit_logs
BEGIN
    SELECT RAISE(ABORT, 'Audit history is append-only');
END;

CREATE TRIGGER transaction_audit_logs_prevent_delete
BEFORE DELETE ON transaction_audit_logs
BEGIN
    SELECT RAISE(ABORT, 'Audit history is append-only');
END;

CREATE TRIGGER transactions_audit_create
AFTER INSERT ON transactions
BEGIN
    INSERT INTO transaction_audit_logs (
        user_id, transaction_id, revision, action, previous_values, new_values,
        changed_at, actor_kind, actor_ref
    ) VALUES (
        NEW.user_id, NEW.id, NEW.revision, 'CREATE', NULL,
        json_object(
        'id', NEW.id,
        'user_id', NEW.user_id,
        'kind', NEW.kind,
        'account_id', NEW.account_id,
        'destination_account_id', NEW.destination_account_id,
        'category_id', NEW.category_id,
        'amount_minor', NEW.amount_minor,
        'transaction_date', NEW.transaction_date,
        'occurred_at_utc', NEW.occurred_at_utc,
        'description', NEW.description,
        'note', NEW.note,
        'idempotency_key', NEW.idempotency_key,
        'revision', NEW.revision,
        'created_at', NEW.created_at,
        'updated_at', NEW.updated_at,
        'voided_at', NEW.voided_at,
        'change_actor_kind', NEW.change_actor_kind,
        'change_actor_ref', NEW.change_actor_ref
    ),
        NEW.updated_at, NEW.change_actor_kind, NEW.change_actor_ref
    );
END;

CREATE TRIGGER transactions_audit_change
AFTER UPDATE ON transactions
BEGIN
    INSERT INTO transaction_audit_logs (
        user_id, transaction_id, revision, action, previous_values, new_values,
        changed_at, actor_kind, actor_ref
    ) VALUES (
        NEW.user_id, NEW.id, NEW.revision,
        CASE WHEN NEW.voided_at IS NULL THEN 'UPDATE' ELSE 'VOID' END,
        json_object(
        'id', OLD.id,
        'user_id', OLD.user_id,
        'kind', OLD.kind,
        'account_id', OLD.account_id,
        'destination_account_id', OLD.destination_account_id,
        'category_id', OLD.category_id,
        'amount_minor', OLD.amount_minor,
        'transaction_date', OLD.transaction_date,
        'occurred_at_utc', OLD.occurred_at_utc,
        'description', OLD.description,
        'note', OLD.note,
        'idempotency_key', OLD.idempotency_key,
        'revision', OLD.revision,
        'created_at', OLD.created_at,
        'updated_at', OLD.updated_at,
        'voided_at', OLD.voided_at,
        'change_actor_kind', OLD.change_actor_kind,
        'change_actor_ref', OLD.change_actor_ref
    ),
        json_object(
        'id', NEW.id,
        'user_id', NEW.user_id,
        'kind', NEW.kind,
        'account_id', NEW.account_id,
        'destination_account_id', NEW.destination_account_id,
        'category_id', NEW.category_id,
        'amount_minor', NEW.amount_minor,
        'transaction_date', NEW.transaction_date,
        'occurred_at_utc', NEW.occurred_at_utc,
        'description', NEW.description,
        'note', NEW.note,
        'idempotency_key', NEW.idempotency_key,
        'revision', NEW.revision,
        'created_at', NEW.created_at,
        'updated_at', NEW.updated_at,
        'voided_at', NEW.voided_at,
        'change_actor_kind', NEW.change_actor_kind,
        'change_actor_ref', NEW.change_actor_ref
    ),
        NEW.updated_at, NEW.change_actor_kind, NEW.change_actor_ref
    );
END;
