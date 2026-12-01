# Team

For risk leads, stream leads and admins: what the people of the streams they run are working on,
over the last 7, 14 or 30 days. Work, not a ranking of people.

- **Risk team:** each person's initiatives, and what waits in them: to prioritise, with the SWCIs,
  blocked, overdue, to verify. Open a line for progress and what they did lately. An initiative
  with several people counts for each of them.
- **SWCI leads:** open work, what is not started, blocked, overdue or with the risk team, and what
  was finished in the period. Work for nobody in particular counts for the SWCI's lead.
- **Activity:** everything that happened to prioritised work, newest first (300 lines).
- Initiatives nobody is on are listed at the top and can be assigned there.

Only the streams the caller leads; admins see all, or the stream chosen in the header. Somebody in
two streams shows each lead only the part in theirs. `GET /api/v1/team`, `services/team_view.py`.
