# Control Tower and Explorer

With `features.risks: false` (the default; Administration > Settings or `LEGO_RISKS`), Lego is
initiatives, SWCIs and their work. The risk register's screens, reports and
administration tabs are hidden, and old risk links go to what replaced them. Nothing is
deleted and its API still works, so this is not a permission. `start.bat full` turns it on.

| Menu | Who |
|---|---|
| Control Tower, Explorer, Priorities, Initiatives, Inbox, Reports | everyone except SWCI leads |
| My work | people who lead a SWCI |
| Administration | admins; stream and risk leads see SWCIs and My streams |
| My work, Inbox | the SWCI lead access level: nothing else |

**Priorities** (`/work`): risk leads open a SWCI, pick initiative rows, assign a SWCI lead and due date, reorder or change dates later. Explorer can also prioritise selected unprioritised rows.

**One status per row** (`services/explorer.py`): not prioritised, not started, in progress,
blocked, to sign off, verify, done. It comes from the row's open priority. By hand a row can
only be set to done or not prioritised, and only while no work is open. After an external check
recorded open, manual done is blocked until external closed. Closed (not needed), once signed
off, counts as done. Setting a done row back to not prioritised starts it afresh.

Explorer and Control Tower leave out closed initiatives (marked complete) and archived or inactive ones;
reopening one brings it back. Only "Finished per week" and reports still count what closed ones finished.

**Control Tower** counts rows per status and shows SWCI by initiative. Every number opens
Explorer on exactly those rows. **Explorer** lists every row the caller may see; filters live in
the address. Choosing one initiative adds its columns. Selected rows can be prioritised,
re-dated, alerted, accepted into Verify, marked external open/closed, or marked complete.

A prioritised row is due on the agreed date, otherwise on its own due date. Up to 20,000 rows are loaded.

Reports of kind `work` (`db/report_seed.py`) use the same rows and can be emailed and scheduled.

Code: `services/explorer.py`, `routes/explorer`, `components/{TowerHome,WorkInbox}.svelte`,
`lib/explorer.ts`, `tests/test_explorer.py`.

## Initiative health

Control Tower has one line per initiative, worst first: health, then not done (not prioritised or
not started), in progress, blocked, to sign off (or verify) and completed, which add up to the
total. With more than 8 it opens on those needing attention. It shows pages of 8, so it never grows, with
search (always across all), sorting and a filter by health. Opening a line gives the reasons (`services/health.py`; the limits
are at the top of that file). Finished counts done plus reported work awaiting sign-off or
verification. Expected is the share of time gone between creation and the target date.

| | When any of these is true |
|---|---|
| Off track | target passed; 25+ points behind expected; 2 or more overdue, or blocked, that are 20% of what's left; 14 days or less with half not prioritised |
| At risk | any overdue or blocked; 10+ points behind; 30 days or less with half not prioritised; nothing moved in 14 days |
| Looking good | none of those, or everything is reported finished |
| Complete | marked complete, or every row done |

The SWCIs holding an initiative up are counted by problem (overdue, blocked, not prioritised);
a count opens a list that can be searched, sorted, grouped by lead and exported. Verdicts cover the rows
the viewer can see, and ignore the stream and lead filters.

## Control Tower charts

| Chart | Answers | Notes |
|---|---|---|
| Status mix | how far along everything is | centre: % done of all items |
| Due in the coming weeks | is work coming that nobody was asked to do | open items with a date; reported work is left out |
| Finished per week | is work getting done | last 8 weeks, Monday to Sunday |
| Open work by lead | who carries it | by the SWCI's lead, at most 12, most overdue first |
| SWCIs needing attention | where to look | colour = status, depth = how many; at most 25. An overdue item is also counted under its status |

All follow the stream and lead filters. SWCIs are ordered everywhere by overdue, blocked,
waiting for the risk team, then most left to do.

Initiatives and SWCIs use the same table (`components/StatusTable.svelte`). A SWCI's badge is the
first that applies: overdue, blocked, to sign off, in progress, not started, all done. Its search
covers the ID, name, lead, delegate and stream; opening a line lists its initiatives.
