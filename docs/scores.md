# SWCI scores

Every SWCI gets a score from 0 to 100 for each quarter, half year and year: how diligently
its work was done. It is worked out only from what was recorded, and always shows why.
It belongs to the SWCI, not to the person leading it.

| Part | Weight | Full marks | Zero |
|---|---|---|---|
| On time | 45 | reported finished by the agreed date | 30 days late |
| Right first time | 20 | accepted without coming back | sent back or re-opened twice (once: half) |
| Responsiveness | 15 | accepted or answered within 1 working day | 5 working days |
| Status kept current | 10 | never more than 7 days without an update | silent throughout (halved if a block was reported only after the date) |
| Nothing left overdue | 10 | nothing open past its date at the end | 30 days overdue |

A part with nothing to go on is left out and the others share its weight. Grades: A 90+,
B 75+, C 60+, D below. Fewer than 3 items due: no score.

## Fairness

- Only the lead's time counts. Waiting for sign-off, or for a report to be sent back, is free.
- A block reported by the date pauses the clock, up to 14 days per item.
- Moving a date is a new agreement if it was done before the date passed, otherwise the item
  is still late (`work_priority.agreed_due`; `original_due` keeps the first date). Migration 0025
  rebuilt both from the audit trail.
- Pushed back with a reason, withdrawn or never prioritised: doesn't count either way.
- Critical initiatives count ×2, high ×1.5.
- A period holds the items whose agreed date falls in it. What was already overdue when it began
  only counts towards "Nothing left overdue". A half year is worked out from its items, not averaged.

## Final scores

The running period is live ("so far"). Three days after a period ends its scores are stored in
`swci_score` with the reasons and the version of the rules (`scoring.RULES`), and don't change any
more. The API does this by itself every 6 hours; `python manage.py scores` does it now.

When a rule changes, raise `scoring.RULES`. Final periods keep their result.

## Who sees what

Admins and the risk team see every SWCI, stream leads those of their streams: the Scorecard
(rank, filter, compare up to 5, CSV), the Control Tower panel, and the grade beside each SWCI.
A SWCI lead sees only their own scores and the reasons, under My work, without any ranking, and
can dispute one with a note. The note goes to the SWCI's other leads and the stream's leads.

Code: `services/scoring.py` (rules), `services/scores.py`, `routes/scorecard`, `lib/score.ts`,
`components/Score*.svelte`, `components/MyScores.svelte`, `tests/test_scores.py`.
Sample past quarters for the demo: `python manage.py demo --history`.
