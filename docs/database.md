# Database

SQLite remains the local default and existing `resumeai.db` is not touched by the deployment work. Production settings require PostgreSQL; SQLAlchemy uses the `psycopg` 3 driver, connection pre-ping, a bounded pool, and recycle interval. Set `DATABASE_URL=postgresql+psycopg://user:password@host:5432/database` (plain `postgresql://` is normalized to the psycopg driver).

Models use SQLAlchemy UUID, JSON, portable string enums, explicit foreign keys, and existing indexes. Phase 7 adds `cdm_snapshots` for immutable schema-versioned job and resume exchange payloads; migration `20261210_cdm` follows the existing model-management migration. Alembic reads `DATABASE_URL` from environment. Use a temporary database when validating migrations rather than a developer database with resume data.

For a fresh local test database:

```powershell
$env:DATABASE_URL = "sqlite:///./phase6-migration-check.db"
alembic upgrade head
alembic downgrade base
alembic upgrade head
Remove-Item Env:DATABASE_URL
```

The CI workflow performs the same forward/downgrade/forward round trip against PostgreSQL 16. Downgrades are suitable for a disposable empty validation database, not production rollback. Production rollback should prefer a forward repair migration or restore plan because application data may have been created under the newer release.

Back up with `pg_dump --format=custom`. Restore to an isolated database with `pg_restore`, then verify application, batch, task, extraction, analysis, and audit relationships. Keep database backups encrypted and restrict restore access because extracted resume text and notes are sensitive.


## Phase 8 migration workflow (PowerShell)

From `C:\Users\rahul\OneDrive\Desktop\resumeai`, a safe migration workflow is:

```powershell
Copy-Item .\resumeai.db .\resumeai.db.backup-before-migration.sqlite
.\.venv\Scripts\alembic.exe current
.\.venv\Scripts\alembic.exe heads
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\alembic.exe current
```

Use the configured database URL and confirm `alembic current` points at the same database the running backend uses. Do not delete or recreate the database. For this Phase 8 work, the actual database had already been backed up to `resumeai.db.backup-phase8-20261210.sqlite`, migrated from `20261210_models` to `20261210_cdm`, and checked for integrity and preserved application records.
