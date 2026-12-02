# 0003 Raw SQL with numbered migrations

**Context.** Evidence rules rely on PostgreSQL features (constraints, triggers, row locks, views).

**Options.** (a) ORM models and generated migrations; (b) SQLAlchemy Core `text()` queries with
hand-written, numbered SQL migrations applied by `scripts/run_migrations.py`.

**Decision.** (b). The runner holds an advisory lock, records each file atomically and refuses
an unknown schema.

**Consequences.** Every query is explicit and reviewable; more hand-written SQL. Applied
migrations are never edited, and the expected count is updated with each new file.
