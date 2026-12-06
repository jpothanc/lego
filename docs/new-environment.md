# Setting up a new environment

Three folders carry Lego to another environment:

| Folder | What |
|---|---|
| `schema/lego_schema.sql` | Every table, for an empty database |
| `data/config/` | Lists, statuses, templates, role permissions: for every environment |
| `data/sample/` | People, streams, SWCIs, initiatives and work, to try Lego out. **Never in production** |

The only configuration file is `server/config/app.yaml`, and it only holds the database
connection. Everything else is in the database.

## Steps

1. Point Lego at the database: edit `server/config/app.yaml`, or set `LEGO_DB_URL` and `LEGO_DB_SCHEMA`.
2. Create the tables, one of:
   - `manage.py migrate` (needs the right to create tables), or
   - a DBA runs `sqlcmd -S <server> -d <database> -E -b -i lego_schema.sql`. For a schema
     other than `lego`: `manage.py schema-sql --schema <name>`.
3. Fill it, from `server/`:

```powershell
.\.venv\Scripts\python manage.py data load            # configuration only
```

```powershell
.\.venv\Scripts\python manage.py data load --sample   # with the sample data, to test
```

4. Let the first admin in:

```powershell
.\.venv\Scripts\python manage.py add-admin <login> --name "<name>"
```

5. Build the pages (`npm run build` in `client/`) and serve `client/build` from a web server
   that sends `/api` to Lego, with `index.html` for any other path.
6. Administration > Settings and > Email: people search, the link to this Lego, and email,
   which is **off** after a load.

## Sign-in

Lego expects the company sign-in in front of it: a gateway that sets the `X-User` header.
The gateway has to remove any `X-User` the browser sends, and nobody may reach Lego's port
around it, or they could claim to be anyone.

`LEGO_AUTH_MODE=dev` (start.bat and demo.bat set it) makes everyone an admin who can act as
anybody. It can only be switched on by that variable on the machine itself, not in the
database or a file that is carried along. Use it to try the sample people on a closed test
machine; never on a shared server. `dev.admin` can't sign in anywhere else.

## The data files

One CSV file per table. Edit them in Excel (save as **CSV UTF-8**) or any editor.

- Dates are `2026-12-31`, yes/no is `yes` or `no`, an empty cell means nothing, `''` an empty text.
- A new row needs little: leave `id`, `created_*`, `updated_*` and `version` empty. Give it
  an id of your own when other files refer to it.
- Excel likes to rewrite dates. Lego then says which file and line.

```powershell
.\.venv\Scripts\python manage.py data load --sample --check   # only check the files
```

`data load` checks everything first, then writes all of it or nothing. It refuses a database
that already has data, and never sends email. People who are already there are kept.

Sample dates are relative to `as_of` in `data/sample/manifest.json`. Loading moves them forward
by whole weeks, so the sample doesn't arrive overdue; `--keep-dates` leaves them. When they
move, past scores are worked out again.

`manage.py data export` writes both folders from the database it is pointed at (`--only sample`,
`--yes` to replace files). It leaves out the audit log, emails, saved views, passwords,
webhooks, the directory connection, the email link and `dev.admin`.
**Don't export from a database with real people into a folder that is shared or committed.**

## A copy of an existing Lego, in one file

To start a new database as a copy of this one (configuration and all the data):

```powershell
.\.venv\Scripts\python manage.py dump-sql      # writes schema/lego_full.sql
```

```powershell
sqlcmd -S <server> -E -b -i schema\lego_full.sql
```

The script creates database `CdsApps` if it isn't there (`--database <name>`; `--database ""`
runs in whatever `sqlcmd -d` connects to), then schema `lego` (`--schema <name>`), every table at
the current version, and every row, in one transaction. It stops without changing anything if Lego
is already in that schema. The file is plain ASCII, so it reads the same in sqlcmd, SSMS or any code page.

Not copied: sign-in sessions (everybody signs in again) and the per-machine settings
(`auth.*`, such as password sign-in, `directory.*`, `cors_origins`). Email, Teams and report schedules
arrive **off**: turn them on in Administration > Email on the environment that should send.
The file holds people's names, emails and password hashes, so git ignores it; keep it as private as the database.
