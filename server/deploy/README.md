# Lego database provisioning (Dev → UAT)

## Option A — preferred (Alembic)

On the UAT SQL Server database (empty or existing Lego schema):

```powershell
cd server
# Point at UAT
$env:LEGO_DB_URL = "mssql+pyodbc:///?odbc_connect=..."
$env:LEGO_DB_SCHEMA = "lego"   # optional; default lego

.\.venv\Scripts\python manage.py migrate
.\.venv\Scripts\python manage.py seed --config-only   # lifecycle, lists, fields (no sample risks)
```

`migrate` creates schema `[lego]`, applies every revision through **0016**, and is safe to re-run.

## Option B — single SQL script (empty database only)

File: [`lego_full_schema_mssql.sql`](lego_full_schema_mssql.sql)

- Creates schema `[lego]`, all platform tables/indexes/FKs
- Stamps `alembic_version` at head **0016**
- **No data** (no users, risks, or lookups)

```bat
sqlcmd -S <uat-server> -d <uat-database> -E -i lego_full_schema_mssql.sql
```

Then from the app host:

```powershell
.\.venv\Scripts\python manage.py seed --config-only
```

Regenerate the script after schema changes:

```powershell
.\.venv\Scripts\python manage.py schema-sql
```

## Do not use the SQL file when

- UAT already has an older Lego schema → use `manage.py migrate`
- You need to copy **data** from Dev → use backup/restore or a controlled ETL, not this DDL
