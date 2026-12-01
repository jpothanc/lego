# Priorities (migrations 0018, 0019, 0022)

## Flow

1. **SWCIs** (Administration → SWCIs; also Priorities → SWCIs): SWCI ID, name, lead,
   delegates, last updated and by whom, plus stream, crew and email group. Add, edit, delete
   (admins, only when nothing refers to it), change several, or paste a list from Excel with a
   preview. Pasting can create missing people as SWCI leads.
2. **Prioritise** (Priorities → To prioritise: initiative, SWCI, items; or open one SWCI, the others stay
   beside it): tick items and click a date (undo is offered), or More… for the rest: tick open risks and
   initiative rows of the application, choose the lead or a delegate (the lead is
   preselected) and the date, for all of them or per item, add a note, order them.
3. **Work** (My work): new priorities wait for the SWCI lead to **Accept** (starts
   In progress) or **Send back** with a reason (removed from their list; risk team is
   notified). After accept they set In progress, Blocked, Completed, Affirmed or Closed
   (not needed), with notes. Only Blocked and Closed require one.
4. **Sign off**: Completed, Affirmed and Closed wait for a risk lead, who accepts or sends
   back with a reason. Nobody can sign off what they reported themselves.
5. **Verify (initiative rows)**: Accepting Completed/Affirmed moves the priority to
   **Verify**. The Risk team checks the external system and records **external open**
   (sends the item back to the SWCI with a reason) or **external closed** (then
   **Mark complete** finishes the work and marks the row done). No live integration —
   status and an optional note/ticket ref only.
6. **Alert or email**: "Send alert" notifies the assigned leads in Lego about their open
   items and dates, for one SWCI or several selected ones. "Email the SWCI" sends mail.
7. **Prioritised**: everything that was prioritised, one line each, to filter by status, SWCI,
   initiative, lead or text. **Progress**: the same as a table, with export.

Risks and "Closed (not needed)" still finish on accept. A risk keeps its own lifecycle:
closing it still needs its evidence and approvals.

## Who

| Who | Can |
|---|---|
| Admins; stream and risk leads of the application's stream | Contacts, prioritise, order, change, remove, email, sign off |
| Risk team | Same board view and prioritise; external verify. Not assigned SWCI work — no Accept on new priorities, no sign-off |
| SWCI leads | Accept or send back new priorities, then report progress |
| Members of the stream | Follow progress |

## Trying it out

`start.bat` runs Lego on a small data set in its own schema (`lego_demo`): 5 SWCIs, 3
initiatives with their own columns, a risk lead, two Risk team people and SWCI leads;
`start.bat full` uses the schema in `config/app.yaml` instead. `demo.bat` is the same on
ports 5081/5181, and `demo.bat reset` (or `manage.py demo --reset`) puts it back; no other
schema is touched. **View as** in the header switches between the admin, the risk lead,
Risk team and the SWCI leads. It only exists with dev sign-in (`auth.mode: dev`),
and what you do is recorded as that person.

## The SWCI lead access level

A third access level beside Admin and User (Administration → Users & access). My work and
Inbox are their whole app: no explorer, reports, initiatives, streams or administration. The server
enforces it with a short allow-list (`SWCI_LEAD_MAY` in `api/deps.py`): every route not
listed answers 403, including ones added later. Their inbox holds only work notices. They
can't be in a stream or approve anything. Someone with the User level can also lead a SWCI;
they keep their normal access.

## Visibility

Being a SWCI lead gives no other access to risks or initiatives. The details
disappear if the item leaves the application, and everything does when the person
is no longer its lead. Finished items stay visible for 90 days. A risk on several
applications can be prioritised for each of them. An application without a stream
can only be managed by admins.

## Email

Uses the channel in Administration → Notifications (off by default, sent through
the server's `sendmail`, so Linux). With it off, nothing is sent.

- **On demand:** "Email the SWCI" shows the recipients and the message first. If the
  recipients change before you press Send, it stops and shows them again.
- **Automatic:** when items are prioritised, and reminders until they are reported finished.
  Both are set in Administration → Email. See [email.md](email.md).
- Recipients are the application's email group and the assigned lead (see below). Group members see the items with all their values, dates and notes even if they can't open Lego.
- Each reminder is claimed in the database before it is sent, so several API
  processes never send it twice. If a process dies between claiming and sending,
  that one reminder is lost rather than repeated.

## Assigned lead

Notifications, reminders and "Email the SWCI" go to the lead an item is assigned to
(plus the email group). The application's other leads can see it and report on it, as
cover. If the assigned lead leaves or is deactivated, everything goes to all the other
leads until it is reassigned. With no lead at all, an item is for whoever leads next.
The lead is stored as `swci_lead.is_default`; every other row is a delegate.

Code: `services/work_priority.py`, `lib/work.ts`, `routes/work`,
`components/{SwciHome,WorkItemDialog,SwciContacts}.svelte`, `tests/test_work_priority.py`, `tests/test_swci_lead.py`.
