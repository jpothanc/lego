# Initiative data: dynamic schemas and templates (migration 0017)

Each initiative (RHEL migration, AC15 remediation, …) can have its own columns
and rows. No code or database change is needed per schema.

- **Schema:** columns have a name, type (text, number, date, yes/no, choice,
  multiple choice, link, person), required flag and choices. One column can be
  the **unique ID** of a row.
  - Every initiative holds its own copy (`initiative_schema`).
  - Removing a column hides it and keeps its data.
  - A type or choice change is checked against existing rows and refused if any
    value wouldn't fit.
- **Archive** (`DELETE /initiatives/{id}`): soft-delete — the initiative leaves
  the board but keeps its rows and links. Risk leads and admins see **Archive**
  on the board, and can **restore** or **delete forever** (`/restore`, `/purge`).
  Permanent delete removes rows, columns and SWCI work for that initiative;
  linked risks stay in the system.
- **Clone** (`POST /initiatives/{id}/clone`): settings and columns, and with `with_data`
  the rows you can see. Copied rows start as not prioritised; due dates are left empty, kept, or
  moved a year (`due_dates`: none, keep, year). Never copies prioritised work, external checks or
  linked risks, and the target date only if given.
- **Clear data** (`GET`/`POST /initiatives/{id}/clear`): deletes all rows, or only the finished
  ones. Columns, settings and assignees stay. Leads and admins only; a lead can't clear rows of
  streams they don't lead. Needs the initiative's name and the number of rows shown, so nobody
  deletes more than they saw. Each deleted row's values go to the audit log. Prioritised work under
  way on a deleted row (here or when deleting single rows) is withdrawn and its leads are told.
- **Templates** (`/initiatives/templates`): create, edit, clone, or save from an
  initiative. Applying one copies its columns, so later template edits never
  touch live data.
- **Rows** (`initiative_item`): every row has a SWCI, required when adding, editing and
  pasting (a blank or unknown one is that row's error; a blank cell keeps an existing row's).
  Then your columns plus status (to do / in progress /
  blocked / done), owner, due date and linked risk. Add one, edit
  inline, bulk set or delete.
- **Paste / upload:** paste from Excel or upload xlsx/csv (5,000 rows at a time).
  Headers are matched to columns and every row is previewed before saving.
  - With no schema yet, columns and types are proposed from the data.
  - A repeated unique ID updates that row (or skips it, your choice).
  - Blank cells never overwrite. Dates are read day first.
  - **Workbooks with many tabs:** every tab is scored against the initiative's columns and the best one
    is read, from its header row on (titles and notes above it are skipped; up to 25 rows are scanned).
    When more than one tab holds a table, Lego asks first (**Which tab?**): each tab with how many of the
    initiative's columns it has, its rows, header row and headers, the best match chosen. Afterwards the
    preview says which tab and why; choose another under **From tab** (`sheet` on the upload).
  - Only the initiative's columns are taken; the others are listed as left out. **Every column, as it is**
    adds them to the initiative first (leads only), so all the data comes in. A sheet may have up to 400
    columns when the initiative already has its own.
- **Who:** admins, stream leads and risk leads create initiatives and define
  schemas and templates. People with `risk.update` work on rows.
- **Assignee:** a risk lead can assign the initiative to **Risk team** people
  (access level). That person prioritises rows to SWCI leads, signs off their
  reports, and marks the initiative **complete** only when every row is `done`
  and no open SWCI work remains. Leads can reopen a completed initiative.
- **Visibility:** a row belongs to its application's stream (or a chosen stream
  if the application has none). People see their streams' rows and rows they own; admins see
  all. Progress counts follow the same rule. An owner outside the stream can
  update a row but not move or delete it. Schemas and templates themselves are
  visible to everyone.
- Unique IDs are unique across the whole initiative, so pasting one that exists
  in a stream you can't see is reported as an error.

- **Identifying columns:** one column, or several together (host + port), identify a row. Set them in
  **Columns** (each one's *Identifies the row*) or while resyncing. Stored on the initiative as
  `key_column` = `host,port` (migration 0042); a row is matched when all of them match, ignoring case.
- **Resync** (`POST /initiatives/{id}/resync/preview` and `/apply`): bring in a fresh extract from the
  source system. Paste or upload it, choose the identifying columns and which column is the
  **status in the source**, and see what every row would do before anything changes:
  - **New**: not in Lego yet, added (as done if the source already shows it closed).
  - **Closed by source**: the row becomes done. SWCI work waiting for the external check is finished;
    any other open work is **taken back** from the SWCI leads.
  - **Reopened by source**: the source still shows it open. A report waiting for verify or sign-off goes
    **back to the SWCI lead** as in progress; a done row without open work is not prioritised again.
  - **Changed**: other values (columns, SWCI, owner, due date) are updated. Blank cells keep what is there.
  - **Not in extract**: Lego rows the extract doesn't have. Keep them, or close them like the source did.
  - **Errors**: rows that can't be used; the rest still can.
  Which source values mean closed is recognised (closed, done, remediated, cancelled…) and can be flipped
  per value in the preview. Each row records the source's status (`external_status`, `external_note`).
  Apply writes everything in one transaction or nothing; each SWCI lead gets one notice saying what
  happened to their work. Who: the initiative's leads, its stream's risk team and its assignees.
  Code: `services/initiative_resync.py`, `components/ResyncWizard.svelte`, `tests/test_resync.py`.

Code: `services/initiative_data.py`, `lib/schema.ts`,
`components/{InitiativeData,SchemaEditor,PasteWizard}.svelte`,
`tests/test_initiative_data.py`.
