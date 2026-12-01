# Streams: who sees what

A stream is a wall. SWCIs belong to a stream; their rows, prioritised work, scores and
emails follow. An initiative belongs to one stream, or is **shared** (no stream).

| Who | Sees | May |
|---|---|---|
| Admin | every stream, or the one chosen in the header | everything; creates streams and people |
| Stream lead / risk lead | the streams they are in | set up initiatives, prioritise and sign off, in the streams they lead |
| Risk team | the streams they are a member of | prioritise, verify; drive the initiatives assigned to them |
| Member | the streams they are a member of | work on rows |
| SWCI lead | My work: only their SWCIs | accept, report, send back |

- Somebody in no stream sees only shared initiatives, without rows. Somebody in several sees
  all of them and can switch between them in the header.
- A shared initiative is visible to every stream; each sees only the rows of its own SWCIs.
  Once it holds rows of a stream a lead doesn't lead, only admins can change its setup, clear,
  archive or delete it. Only admins can make one shared.
- A row goes only into the stream of its initiative, and assignees must be members of it.
- What isn't walled: column templates (no data), names in people pickers, saved views.
  Email groups, the audit log, the email audit and scheduled reports belong to admins and
  cover every stream.
- A person with the "See all streams" permission is not walled. Don't grant it to Users.

How it works: `services/streams.py` is the only place that decides; every list filters with it,
and `api/deps._wall` answers 404 for any initiative, SWCI or stream in a path the caller can't
see, whatever the endpoint. The header choice travels as `X-Stream`; it narrows, never widens.
`tests/test_walls.py` walks every endpoint as every kind of person of another stream.

To give somebody access: right-click a stream (Administration → Streams) or a SWCI
(Administration → SWCIs, Priorities) and choose **Give access**. People new to Lego are added
on the way, with the access level that goes with the role (`services/access.py`). Select several
people (Users & access) or several SWCIs first to do it in bulk: up to 1000 combinations, each
given or refused on its own with the reason. Giving access never lowers a role somebody has.

Migration 0028 puts each existing initiative in the stream its rows are in, and existing risk
team people in every active stream (what they saw before): take them out under Administration
→ Users. Demo: `python manage.py demo --streams` adds the second stream.
