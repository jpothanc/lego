# Lego

A configurable risk register and control tower for software components (SWCIs).
It gives stream leads, risk leads and engineering teams one place to see who
owns what, what is overdue and how remediation is going.

| Part | Stack | Port |
|---|---|---|
| API | Python 3.10+, FastAPI, SQLAlchemy Core, Alembic, pyodbc | 5080 |
| UI | SvelteKit (static SPA), TypeScript, ECharts | 5180 |
| Database | SQL Server, schema `lego` (SQLite for tests) | |

## Run it

Needs Python 3.10+, Node.js, ODBC Driver 17 for SQL Server, and a Lego database.
On Windows, `start.bat` sets up the environment, applies migrations and starts
both processes on the small demo data set (schema `lego_demo`, created on first run).
`start.bat full` uses the schema in `config/app.yaml`, as the commands below do:

```powershell
cd server
py -3 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python manage.py migrate
.\.venv\Scripts\python manage.py serve     # http://127.0.0.1:5080/docs
```

```powershell
cd client
npm install
npm run dev                                # http://localhost:5180
```

`npm run build` writes the static site to `client/build`. The dev server proxies
`/api` to port 5080; set `LEGO_API_PROXY` to point it elsewhere.

### A new environment

`manage.py migrate` creates every table in an empty database and upgrades any other.
`data/` carries the configuration and sample data. See [docs/new-environment.md](docs/new-environment.md).

## What it does

### Risks

- **Control Tower:** KPIs, trends, application heat map and a 5×5 risk matrix.
  Figures open the Explorer with matching filters.
- **Risk Explorer:** search, filters (custom fields included), sorting, grouping,
  saved and shareable views, inline and bulk edit, CSV/Excel export.
- **Scoring:** inherent and residual, each likelihood 1–5 × impact 1–5. Low 1–4,
  Medium 5–9, High 10–14, Critical 15–25.
- **Lifecycle:** statuses and allowed steps are data. A step can require a reason,
  evidence, a permission, four-eyes approval or an end date.
- **Acceptance:** accepting a risk needs an approver other than the requester and
  an end date (2 years at most). When it lapses, the risk returns to its initial
  status. The API checks hourly.
- **Evidence:** labelled links and uploaded files (15 MB each).
- **Quick add** (press `N`) and **bulk import** from Excel, CSV or a paste.
- **Archive:** archived risks can be restored or permanently deleted by admins.

### Streams and access

A stream (e.g. Agency Trading) owns applications and their risks. In the code and
database a stream is a `team`.

| Who | Sees | Can |
|---|---|---|
| Admin | Everything | Everything, including creating streams and appointing stream leads |
| Stream lead | Their streams | Add and remove risk leads and members; approve acceptances |
| Risk lead | Their streams (same screens as Risk team) | Add and remove members; approve acceptances; assign initiatives to Risk team |
| Risk team | Same view as a risk lead | Prioritise SWCI work, sign off, mark initiative complete when assigned |
| Member | Their streams | Work the stream's risks; propose acceptances |
| SWCI lead | Their SWCIs' prioritised work | Report progress on assigned items (My work + Inbox only) |

- Admin and User are system-wide access levels. Stream roles come on top, and one
  person can have different roles in different streams.
- Everyone also sees risks they are named on: raised, own, remediate, must approve,
  or whose application they own or were granted.
- What Users may do is set in **Administration → Users & access**.
- A new risk takes its primary application's stream unless one is chosen.
  **Applications → Assign to stream** maps many applications at once.

### Initiatives

Workstreams such as RHEL migration or AC15 remediation. Each can have its own
columns and rows, reusable schema templates, and paste from Excel. Risks can be
linked too. See [docs/initiative-data.md](docs/initiative-data.md).

### Control Tower and Explorer

Every initiative row with one status, by SWCI and initiative. The risk register's screens are
hidden by default (`features.risks`). See [docs/explorer.md](docs/explorer.md).

### Priorities

Administration → SWCIs holds each SWCI's lead and delegate. Risk leads choose which risks and initiative rows each SWCI works on next and by
when. SWCI leads (an access level limited to My work) report back, and a risk lead signs off. Email reminders go out as
dates approach. See [docs/priorities.md](docs/priorities.md). Each SWCI is scored by
quarter, half year and year: [docs/scores.md](docs/scores.md).
Emails and their settings: [docs/email.md](docs/email.md).

### Working day to day

- **My work** lists what is assigned to you; **Inbox** lists approvals, your
  streams' unassigned queue, acceptances about to end, and notifications.
- You follow risks you raise, own or work on, and can follow others. `@user` in a
  comment notifies that person.
- **Application 360** shows one application's risks, trend and owners.
- **Reports:** templates, previews and scheduled email.
- **Reminders and escalations** by email or Teams, configured in Administration.

### Administration

Value lists, custom fields, lifecycle, email groups, notifications, users and
access, streams, archive, and the audit log. These are data, so changing them
needs no code change.

## Configuration

`server/config/app.yaml` holds the database connection and nothing else. Every other
setting is in the database (Administration). Environment variables win over both:

| Variable | Purpose |
|---|---|
| `LEGO_DB_URL`, `LEGO_DB_SCHEMA` | Database (default: Windows auth to `localhost` / `CdsApps`, schema `lego`) |
| `LEGO_AUTH_MODE` | `header` (default), `dev` or `entra`. Only here, never in a file or the database |
| `LEGO_DEV_USER`, `LEGO_DEV_ROLES` | Who you are in `dev` mode |
| `LEGO_CORS_ORIGINS` | Allowed browser origins, comma separated |
| `LEGO_CONFIG_DIR` | Folder holding `app.yaml` |
| `LEGO_EVIDENCE_DIR` | Where evidence was kept before 0029 moved it into the database |
| `LEGO_DIRECTORY_PROVIDER`, `LEGO_LDAP_*` | People search against Active Directory. The password only here: `LEGO_LDAP_BIND_PASSWORD` |
| `LEGO_BASE_URL`, `LEGO_SENDMAIL`, `LEGO_TEAMS_WEBHOOK` | Links and channels for notifications |

**Before exposing it to anyone else:**

- `dev` has no sign-in. Every request acts as an admin, and headers can impersonate
  anyone. `start.bat` and `demo.bat` set it; local use only, and `serve` refuses it on
  any address but this machine's own.
- `header` trusts `X-User` from a reverse proxy. The proxy must strip that header
  from incoming requests, and nothing else may reach the API directly.
- `entra` is reserved and not implemented.
- Keep secrets in environment variables, not in `app.yaml`.

## Commands

Run from `server` with `.\.venv\Scripts\python manage.py <command>`:

| Command | What it does |
|---|---|
| `migrate` | Create the tables in an empty database, or upgrade them |
| `data load [--sample] [--check]` | Fill a new environment from `data/` ([how](docs/new-environment.md)) |
| `data export [--yes]` | Write `data/` from this database |
| `add-admin LOGIN` | Let somebody in as Admin |
| `seed [--config-only]` | Default configuration, with or without sample data; refuses if there is any already |
| `seed --reset` | **Deletes all Lego data**, then seeds. Asks for confirmation |
| `seed-initiatives` | Adds sample initiatives to existing risks |
| `snapshot` | Records today's risk snapshot |
| `expire-acceptances` | Sends lapsed acceptances back for review |
| `work-reminders [--dry-run]` | Email reminders for prioritised work. The API also runs this by itself |
| `notify [--dry-run] [--force]` | Runs reminder and escalation rules |
| `reports [--dry-run] [--force]` | Runs due report schedules |
| `schema-sql` | Regenerates `schema/lego_schema.sql` (after every change to the tables; a test checks) |
| `schema-doc` | Regenerates [docs/schema.md](docs/schema.md) and `.html`, every table and setting (a test checks) |
| `serve [--port N] [--reload]` | Starts the API; without `--reload`, restart it after code changes |

`notify` and `reports` don't run by themselves; schedule them.

## Code

```
server/
  manage.py          CLI
  config/            app.yaml (the database connection)
  migrations/        Alembic
  app/api/           routes and request schemas (thin)
  app/services/      business logic; every permission check happens here
  app/domain/        custom field validation
  app/security/      Principal and permission catalogue
  app/db/            tables, engine, seed data
  tests/
client/src/
  routes/            pages
  lib/               API client, session, shared helpers
  lib/components/    DataGrid, Select, Modal and others
docs/
```

Things worth knowing before changing it:

- **Visibility** is one rule, `risk_query.scope_condition`, used by every risk
  query. Keep it a `UNION` of index lookups: an `OR` of `EXISTS` made dashboards
  about six times slower at 60,000 risks. Initiative rows have their own rule in
  `initiative_data.py`.
- **Audit:** changes are written to `audit_event` in the same transaction. On a
  migrated SQL Server database a trigger blocks updates and deletes.
- **Concurrency:** edits send the row's `version`; a stale one gets a 409.
- **Custom fields** live in an `attributes` JSON column, described by
  `field_definition`.
- **Migrations** must not import `app.db.tables`; that is what broke empty
  databases (see above).

## Tests

```powershell
cd server
.\.venv\Scripts\python -m pytest tests -q
```

Tests use in-memory SQLite, which misses some SQL Server errors. Run the read-only
smoke tests against a SQL Server schema after changing queries:

```powershell
$env:LEGO_TEST_MSSQL_SCHEMA = "lego_perf"; .\.venv\Scripts\python -m pytest tests/test_mssql_smoke.py -q
```

Type-check the client with `npm run check` in `client`.
