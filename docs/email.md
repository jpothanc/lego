# Email

Everything is set in **Administration → Email** (admins), and every change is audited.

| Setting | What it does | Default |
|---|---|---|
| Send emails | Master switch. Off: nothing leaves Lego | off |
| Link to this Lego | Where the buttons in emails go. `LEGO_BASE_URL` on the server wins over it | http://localhost:5180 |
| From address, mail program | Handed to `sendmail` on the server (Linux) | |
| Initiative assigned | To risk team members, when an initiative is assigned to them | on |
| Items prioritised | To the assigned SWCI lead and the email group, with every item, its values, date and note. Also when the lead or date changes | on |
| Reminders | To the same people, until the items are reported finished | on |
| Start / then every / once overdue every | 5 days before, every day, every day. 0 once overdue: none | 5 / 1 / 1 |

Set the link once in each environment (DEV, UAT, production), then use **Send test**, which
works while sending is off.

- **For one occasion:** the forms that assign an initiative or prioritise items have an
  "Email them" tick, preset from the settings, and **Preview email**.
- **By hand:** "Email assignees" on an initiative, "Email the SWCI" on a SWCI. Both preview
  first, take a message, and stop if the recipients changed since.
- The person who assigns isn't emailed. Adding someone to an initiative tells only them.

## Email audit

The bottom of the page lists every email Lego sent, tried to send or dropped, whichever way it
was sent: automatic, by hand, reminders, reports, risk notifications and tests. Choose the last
day, 7, 17 or 30 days, everything, or any dates (a bar in the chart picks its day); filter by kind
of email and status; search people, addresses and subjects; export as CSV. A row opens the email
exactly as it was sent, with its history. Each outcome is also an `email` entry in the append-only
audit log, which can't be changed. The filters are in the address, so a view can be shared.

One item is shown as a card. Several are one row each, under their SWCI and initiative; what is the
same for all (lead, note) is said once above. At most 80 rows, so mail programs don't cut the email.

## How sending works

Automatic emails are queued in `mail_queue`, in the same transaction as the assignment, and
sent by the API about 15 to 25 seconds later. Assigning many things at once becomes one email
per person. The text is written when it is sent, so what was taken back or finished in the
meantime is left out. Failures are retried every 5 minutes, 5 times. What couldn't be sent
for a day is dropped as old news. If the API stops while sending, that email is marked failed
rather than sent twice. The list at the bottom of the page shows every email; a failed one
can be sent again.

Reminders run every 30 minutes between 7:00 and 19:00 server time; each is claimed in
`work_reminder` first, so several API processes never send one twice.

Email used to need a second switch, "Enable scheduled notifications". It now only governs the
risk register's own rules (Administration → Risk notifications, when `features.risks` is on).

Code: `services/mail_queue.py` (settings, queue), `services/mailer.py` (initiative emails,
sending, log), `work_priority.py` (`work_mail`, `reminders`), `components/EmailAdmin.svelte`,
`EmailChoice.svelte`, `MailPreview.svelte`, `tests/test_mail.py`.
