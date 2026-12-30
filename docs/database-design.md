# Smart Finance AI · Phase 2 database design

## Scope

Use a single local SQLite database with six tables. Seed one default user named **My Finance** in the initial release. Resolve that user in the application and pass their ID explicitly on every operation. A later authenticated session can resolve a different ID, using the same tables and ownership constraints.

The first release uses INR (₹), accepts manual entry, supports cash, bank and other accounts, resets budgets monthly, and records every transaction creation, edit and void. Authentication, credit cards, imports, additional currencies and foreign exchange are future work.

## Table definitions

**Required** means NOT NULL. **Optional** means NULL is allowed and is the implicit default. **—** means the caller supplies the value unless stated otherwise. The database assigns integer primary keys. All financial tables include a required `user_id` with a foreign key to `users.id`.

### users

| Column | SQLite type | Constraint | Default | Purpose |
|---|---|---|---|---|
| id | INTEGER | PK | Generated | Owner identity |
| display_name | TEXT | Required, nonblank | — | Name shown in the application. Initialization supplies My Finance. |
| currency_code | TEXT | Required, INR only | INR | Currency inherited by all amounts owned by the user |
| time_zone | TEXT | Required, valid IANA identifier checked by application | Asia/Kolkata | Local transaction date and month boundaries |
| created_at | TEXT | Required | CURRENT_TIMESTAMP | UTC creation time |
| archived_at | TEXT | Optional | NULL | Marks an inactive profile |

### accounts

| Column | SQLite type | Constraint | Default | Purpose |
|---|---|---|---|---|
| id | INTEGER | PK | Generated | Account identity |
| user_id | INTEGER | Required, FK | — | Account owner |
| name | TEXT | Required, nonblank | — | Account display name |
| name_key | TEXT | Required, unique per user | — | Normalized identity for name matching |
| kind | TEXT | Required, cash, bank or other | — | Account classification |
| opening_balance_minor | INTEGER | Required, signed | 0 | Starting balance in paise, immediately before activity on the opening date |
| opening_date | TEXT | Required, local YYYY-MM-DD | — | First date covered by the ledger |
| created_at | TEXT | Required | CURRENT_TIMESTAMP | UTC creation time |
| archived_at | TEXT | Optional | NULL | Removes account from new-entry choices while keeping its history |

### categories

| Column | SQLite type | Constraint | Default | Purpose |
|---|---|---|---|---|
| id | INTEGER | PK | Generated | Category identity |
| user_id | INTEGER | Required, FK | — | Category owner |
| name | TEXT | Required, nonblank | — | Category display name |
| name_key | TEXT | Required, unique per user and kind | — | Normalized identity for name matching |
| kind | TEXT | Required, income or expense | — | Controls transaction and budget eligibility |
| created_at | TEXT | Required | CURRENT_TIMESTAMP | UTC creation time |
| archived_at | TEXT | Optional | NULL | Removes category from new-entry choices while keeping its history |

### transactions

| Column | SQLite type | Constraint | Default | Purpose |
|---|---|---|---|---|
| id | INTEGER | PK | Generated | Transaction identity |
| user_id | INTEGER | Required, FK, immutable | — | Transaction owner |
| kind | TEXT | Required, income, expense or transfer | — | Determines financial treatment |
| account_id | INTEGER | Required, same-user composite FK | — | Receiving account for income, source for expense or transfer |
| destination_account_id | INTEGER | Same-user composite FK, required only for transfers | NULL | Receives the transferred amount |
| category_id | INTEGER | Same-user, same-kind composite FK, required for income and expense | NULL | Classifies non-transfer transactions |
| amount_minor | INTEGER | Required, positive | — | Exact amount in paise |
| transaction_date | TEXT | Required, local YYYY-MM-DD | — | Date used for balances, reports and budgets |
| occurred_at_utc | TEXT | Optional, valid UTC timestamp when provided | NULL | Date and time when the event time is known |
| description | TEXT | Required, nonblank | — | Short transaction description |
| note | TEXT | Optional | NULL | Additional user context |
| idempotency_key | TEXT | Optional, unique per user when supplied, immutable | NULL | Identifies a retry of one manual submission |
| revision | INTEGER | Required, increments by one per edit or void | 1 | Orders audit history and supports conflict detection |
| created_at | TEXT | Required, immutable | CURRENT_TIMESTAMP | UTC creation time |
| updated_at | TEXT | Required | CURRENT_TIMESTAMP | UTC time of the most recent change |
| voided_at | TEXT | Optional, terminal once set | NULL | Excludes a voided transaction from balances, analytics and budgets |
| change_actor_kind | TEXT | Required, local_profile, authenticated_user or system | — | Actor class supplied by the trusted write operation |
| change_actor_ref | TEXT | Required, nonblank | — | Stable actor reference. The local app uses `local:<user_id>`. |

### budgets

| Column | SQLite type | Constraint | Default | Purpose |
|---|---|---|---|---|
| id | INTEGER | PK | Generated | Budget identity |
| user_id | INTEGER | Required, FK | — | Budget owner |
| month_start | TEXT | Required, valid YYYY-MM-01 | — | First local day of the budget month |
| category_id | INTEGER | Optional, same-user composite FK | NULL | Expense category, or overall budget when NULL |
| category_kind | TEXT | Required, fixed to expense | expense | Enforces expense scope through the category foreign key |
| limit_minor | INTEGER | Required, zero or greater | — | Monthly limit in paise |
| created_at | TEXT | Required | CURRENT_TIMESTAMP | UTC creation time |
| updated_at | TEXT | Required | CURRENT_TIMESTAMP | UTC time of latest edit |
| archived_at | TEXT | Optional | NULL | Marks an inactive budget |

### transaction_audit_logs

| Column | SQLite type | Constraint | Default | Purpose |
|---|---|---|---|---|
| id | INTEGER | PK | Generated | Audit entry identity |
| user_id | INTEGER | Required, FK | — | History owner |
| transaction_id | INTEGER | Required, same-user composite FK | — | Transaction being tracked |
| revision | INTEGER | Required, unique with user and transaction | — | Revision after the recorded operation |
| action | TEXT | Required, CREATE, UPDATE or VOID | — | Operation recorded |
| previous_values | TEXT | NULL for CREATE, JSON object for UPDATE or VOID | NULL | Complete snapshot before the change |
| new_values | TEXT | Required, JSON object | — | Complete snapshot after the change |
| changed_at | TEXT | Required | — | UTC timestamp for the operation |
| actor_kind | TEXT | Required, local_profile, authenticated_user or system | — | Actor class at the time of the operation |
| actor_ref | TEXT | Required, nonblank | — | Stable actor reference at the time of the operation |

## Relationships and indexes

- Each user owns zero or more accounts, categories, transactions, budgets and audit entries. A transaction has one primary account, optionally one transfer destination, and a category only for income or expense. A budget has an optional expense category. Each transaction has one or more audit entries after creation.
- Composite foreign keys resolve financial references under the same `user_id`. Parent keys are `accounts(user_id, id)`, `categories(user_id, id, kind)`, and `transactions(user_id, id)`. Referencing category kind prevents using an income category for an expense or budget. Transaction checks enforce the shape of transfer records because a SQLite composite foreign key with a NULL component does not require a matching parent.
- Two partial unique budget indexes allow one active overall budget per user and month, and one active category budget per user, month and expense category. Additional indexes cover transaction history by user/date, account and category lookups, budget months, and audit history. [SQLite foreign keys](https://www.sqlite.org/foreignkeys.html) · [SQLite partial indexes](https://sqlite.org/partialindex.html)

## Transaction audit workflow

1. **Create.** Resolve the owner and actor in the service. Validate the manual input. Insert an active transaction at revision 1. An AFTER INSERT trigger automatically appends a CREATE row with a NULL previous snapshot and a complete new snapshot. A retry with the same user and idempotency key returns the existing operation when its inputs match the original CREATE snapshot, even if the transaction was edited later. It does not create another financial record or audit entry. Reusing the key for different inputs is a conflict.
2. **Edit.** Read by resolved user ID and transaction ID. Update using both IDs and the expected revision, then increment the revision by one. A stale revision changes zero rows and prompts a reload. The AFTER UPDATE trigger records both snapshots and the UPDATE action. Set the UTC change time and actor in the same write.
3. **Void.** Use the same revision check. Set `voided_at` and `updated_at` to the same UTC instant and increment the revision. Preserve the financial fields. The trigger records VOID and both snapshots. A voided row is terminal. A correction after voiding is a new transaction.
4. **Commit.** Apply each operation in one SQLite write transaction. Because audit insertion is part of the triggering statement, a failed audit insert aborts the financial write. The caller rolls back the enclosing operation on error. Do not suppress constraint failures or use `INSERT OR REPLACE` for financial or audit records.
5. **Protect history.** Database triggers reject audit updates and deletes and transaction deletes. On normal application connections, use a SQLite authorizer to deny direct inserts into the audit table except from the two designated triggers. Restrict schema changes to migrations, protect the database and its backups with file permissions, and deny normal code access to arbitrary write SQL. These measures cover the application and its connections. A file owner with unrestricted database access can still change the file.

### Passing the actor to SQLite

Resolve the owner and actor in the trusted application service before opening the write transaction. In single-user mode, derive the actor kind `local_profile` and actor reference `local:<user_id>` from the active local profile. The entry form supplies transaction details. The service supplies ownership and actor values.

Bind `change_actor_kind` and `change_actor_ref` as SQL parameters in the same INSERT or UPDATE as the transaction change, including a void. Resolve and bind them anew on every mutation so an update cannot accidentally reuse the previous actor. Scope updates to the resolved owner, transaction ID and expected revision. The AFTER trigger copies `NEW.change_actor_kind` and `NEW.change_actor_ref` into the audit row, while the old snapshot retains the prior actor metadata. The required columns and database checks reject missing or invalid actor fields. A failed write or audit insert rolls back the operation.

This method passes actor information with the row itself. It works across pooled or reused connections without temporary tables, connection-local variables or cleanup between requests. The trusted write service must set these parameters explicitly on every write and restrict normal application writes to its approved statements.

Actor references identify the acting principal independently of the owner. Authentication can later supply a namespaced stable identity, such as an issuer and subject for an authenticated actor. There is no password column or authentication workflow in this release. Snapshots use fixed field names, store integer paise and IDs, and contain the same sensitive notes as transaction history. Apply the same access restrictions to both. [SQLite triggers](https://sqlite.org/lang_createtrigger.html) · [SQLite transactions](https://sqlite.org/lang_transaction.html) · [SQLite JSON](https://sqlite.org/json1.html)

## Balances, budgets and lifecycle

- **Money.** Parse user input with Python Decimal and reject amounts with unsupported precision rather than silently rounding. Convert to integer paise and validate the SQLite integer range before writing. Keep currency fixed at INR in this release.
- **Balances.** For the resolved user and an account, start with its signed opening balance. Add income received and inbound transfers. Subtract expenses paid and outbound transfers. Include only non-voided transactions through the requested local date. A balance before the opening date is undefined. Reject transaction dates before either affected account opens. A transfer has one amount and one date, moves that amount between distinct accounts, and leaves the user's combined balance unchanged.
- **Periods.** Validate actual calendar dates and timestamps in the application. The database date pattern checks catch malformed shapes. Store real local dates independently of optional UTC event timestamps. Compare monthly activity against the inclusive first day and exclusive first day of the next month. A user's time-zone change does not rewrite stored transaction dates.
- **Budgets.** Sum non-voided expense rows for the owner and month. For a category budget, match its category ID. For the overall limit, include all expense categories. Income and transfers contribute zero. Remaining is the greater of zero or limit minus actuals. Overage is the greater of zero or actuals minus limit. A month has a fresh budget period. If no limit has been set for a month, show it as unset.
- **Lifecycle.** Archive users, accounts, categories and budgets. Archived accounts and categories remain available in history while unavailable for new assignments. Keep historical references through persistent IDs. A later rename changes the display name on reports while leaving those references intact. Normalized account and category names are reserved even after archival. Do not change an account's opening balance or date through routine edits after activity exists. Block normal hard deletes of financial and audit records. Keep audit history indefinitely during normal application usage. The full-data reset below is the only supported path for permanent erasure.
- **Security boundary.** Enable and verify `PRAGMA foreign_keys = ON` and `PRAGMA recursive_triggers = ON` on each connection before starting transactions. Use bound SQL parameters for values. Scope reads, writes, reports, exports and audit history to the user ID resolved by the application. Foreign keys enforce relationship ownership. The application enforces which user can read or write a row. Avoid embedding audit snapshots, original notes, or cross-user financial data in a shared retrieval index.

## Full-data reset and retention

Audit records are retained indefinitely during normal use, including after a transaction is voided or a profile is archived. There is no age-based purge, single-record erasure or per-user purge. The only permanent erasure operation is an explicitly requested and confirmed **full-data reset**. A reset covers every profile and all records in the six tables, including every associated transaction audit entry.

Run the reset outside the normal write path. Show its full scope before confirmation, stop writes, and close all database connections. Replace the entire store with a fresh initialized database, removing the old database and associated journal, WAL or shared-memory files where present. Remove application-managed backups and snapshots that contain the old data so they cannot restore erased records. Identify any user-managed exports or external backups separately and disclose that they are outside the application’s control. Report reset failures or any managed copies that could not be removed. The reset does not relax append-only triggers on the old store or retain a backup of erased data.

## Default profile and starter data

On first initialization and after a confirmed full-data reset, create one default profile named **My Finance** with INR as its currency and the configured local time zone. Attach all starter accounts and categories to its generated `user_id`.

| Starter account | Kind | Opening balance | Opening date |
|---|---|---|---|
| Cash | `cash` | ₹0 (0 paise) | Profile initialization date in its local time zone |
| Bank | `bank` | ₹0 (0 paise) | Profile initialization date in its local time zone |

| Category kind | Starter categories |
|---|---|
| Income | Salary, Freelance, Business, Interest, Gifts received, Other income |
| Expense | Groceries, Dining, Transport, Housing, Utilities, Shopping, Healthcare, Education, Entertainment, Other expense |

Initialize the profile and starter rows together in a single database transaction. Populate normalized name keys using the same rules as custom entries. Rerunning initialization against an active database must leave existing names, balances and archived statuses intact. Leave transactions, budgets and audit history empty in a fresh database. Opening balances are account fields, so zero-balance setup creates no transaction or audit entry.

## Future extensions

| Feature | Extension path |
|---|---|
| Credit cards | Add a deliberately designed liability account model after deciding how to represent balances, statement periods, fees, interest and repayments. Repayments can be modeled as transfers once the liability rules are defined. |
| CSV imports | Introduce import batches and source identifiers if required. Keep per-user deduplication and use the same validation and audited write path as manual entry. |
| Multiple currencies | Add account and budget currency explicitly and migrate existing rows as INR. Decide currency units, reporting currency and valuation policy before supporting other currencies. Cross-currency transfers would need separately recorded source and destination amounts and exchange-rate information. |
| Authentication | Map authenticated provider identities to existing user IDs. Resolve the acting principal and authorized owner at the application boundary. Introduce credential storage only if the authentication design requires it. Keep the Phase 1 local profile distinct from a verified identity. |

## Reference SQL for a future migration

This proposal targets SQLite 3.50.4 from the Phase 1 environment. The statements below belong in a future versioned migration. Run connection pragmas before the migration transaction. Create the parent tables first, then the child tables, indexes and triggers, and apply the default profile and starter data in a separate initialization step.

```sql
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
```

## Acceptance checks for the future migration

- Verify all six tables, foreign key activation on each connection, and cross-user account, category and audit references being rejected.
- Check invalid calendar dates, amount precision, category kind mismatches, duplicate monthly limits, and duplicate manual submission retries.
- Confirm all three audit actions and exact snapshots, failed audit insertion rolling back the write, conflicting revisions being rejected, and append-only protections.
- Verify each mutation binds the current actor explicitly and successive writes on a reused SQLite connection produce the correct audit actors.
- Verify initialization creates exactly one My Finance profile, the two zero-balance accounts, and one copy of each starter category. Rerunning initialization preserves user changes.
- Verify archiving and voiding retain audit history, and only a confirmed full-data reset removes it along with the other financial data. Verify that the fresh store has starter data and no old transactions or audit entries.
- Confirm transfer balance effects, void exclusion, budget month boundaries, and that unused funds from the prior month do not affect the current budget.

