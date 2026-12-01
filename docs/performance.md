# Built for thousands of SWCIs

Measured on SQL Server with 4,000 SWCIs, 40,000 initiative rows and 37,000 pieces of work.

- **Big lists** go through `app/api/fast.py`: plain JSON, gzipped, with an ETag (unchanged = 304), and
  kept up to 15 s per caller, rights and stream. Every write adds an audit row, and a newer audit
  row drops what was kept, so a change is always seen at once (`tests/test_fast.py`). **A new kind
  of write has to be audited**, or it shows up to 15 s late.
- **No query per row.** Permissions and names are read once for a list, not per line.
- **Only what a screen needs:** Explorer loads open items, then the finished ones; To prioritise,
  Inbox and a person on Team ask for just theirs; Priorities loads items only on the tabs with items.
- **The browser** keeps the last answer of each list while the page is open: a screen opens on it
  at once and is checked in the background. Big data is `$state.raw`; tables only draw visible rows.
