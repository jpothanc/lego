"""How a SWCI's diligence score is worked out. Pure rules, no database.

0 to 100 from five parts, each the (initiative-weighted) average over the items whose
agreed date falls in the period. A part without data is left out and the others share
its weight. Every item carries the sentences that cost it points.

The lead is only measured on the lead's time: the days an item waits for the risk team
never count, nor (up to a limit) the days it was blocked and said so before the date.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from datetime import date, datetime, timedelta, timezone

RULES = 1                       # stored with every frozen score; raise it when a rule changes
PARTS = [("on_time", "On time", 45), ("right", "Right first time", 20), ("response", "Responsiveness", 15),
         ("current", "Status kept current", 10), ("left", "Nothing left overdue", 10)]
LATE_ZERO = 30                  # days late at which nothing is left
BLOCK_CAP = 14                  # days a block reported in time may pause the clock, per item
RESPONSE_FREE, RESPONSE_ZERO = 1, 5     # working days to accept or answer
QUIET = 7                       # days without an update before it counts as silence
MIN_ITEMS = 3                   # fewer than this is not a score
WEIGHT = {1: 2.0, 2: 1.5}       # by initiative priority (critical, high)
GRADES = [(90, "A"), (75, "B"), (60, "C"), (0, "D")]
REPORTED = ("completed", "affirmed", "closed")


# ── periods: "2026-Q3", "2026-H2", "2026" ────────────────────────────

def period(key: str) -> tuple[date, date]:
    """First and last day. ValueError if it isn't a period."""
    y = int(key[:4])
    if not 2000 <= y <= 2100:
        raise ValueError(key)
    if len(key) == 4:
        m, n = 1, 12
    elif len(key) == 7 and key[4:6] == "-Q" and key[6] in "1234":
        m, n = 3 * int(key[6]) - 2, 3
    elif len(key) == 7 and key[4:6] == "-H" and key[6] in "12":
        m, n = 6 * int(key[6]) - 5, 6
    else:
        raise ValueError(key)
    e = m + n
    return date(y, m, 1), (date(y + 1, 1, 1) if e > 12 else date(y, e, 1)) - timedelta(days=1)


def kind_of(key: str) -> str:
    return "year" if len(key) == 4 else "quarter" if key[5] == "Q" else "half"


def key_for(d: date, kind: str) -> str:
    return "%d" % d.year if kind == "year" else "%d-Q%d" % (d.year, (d.month + 2) // 3) if kind == "quarter" else "%d-H%d" % (d.year, (d.month + 5) // 6)


def previous(key: str) -> str:
    return key_for(period(key)[0] - timedelta(days=1), kind_of(key))


def label(key: str) -> str:
    return key if len(key) == 4 else "%s %s" % (key[5:], key[:4])


@lru_cache(maxsize=50000)
def _offset(hour: datetime) -> timedelta:
    """Local time minus UTC. Asked for every event, and the same for a whole hour."""
    return hour.replace(tzinfo=timezone.utc).astimezone().utcoffset()


# ── one item ─────────────────────────────────────────────────────────

@dataclass
class Event:
    at: datetime
    actor: str
    action: str
    status: str | None = None

    @property
    def day(self) -> date:
        """Server-local day: the calendar the due dates are on."""
        return (self.at + _offset(self.at.replace(minute=0, second=0, microsecond=0))).date()


def workdays(a: date, b: date) -> int:
    """Working days from a to b; 0 the same day."""
    n, d = 0, a
    while d < b and n < 60:
        d += timedelta(days=1)
        n += d.weekday() < 5
    return n


def _share(x: float) -> float:
    return round(max(0.0, min(1.0, x)), 4)


def _n(n: int, word: str = "day") -> str:
    return "%d %s%s" % (n, word, "" if n == 1 else "s")


def item(due: date, assigned: Event, events: list[Event], as_of: date, *, ended: bool) -> dict | None:
    """What one item is worth on ``as_of``. ``ended``: the period is over, so an item due on its
    last day and not reported counts as late. None if it can't be judged yet."""
    ev = sorted((e for e in events if e.day <= as_of), key=lambda e: e.at)
    reported: date | None = None            # standing report; None again when it is sent back
    responded: date | None = None
    blocked_at: date | None = None
    waited = held = returns = 0
    decided = late_block = False
    touched: list[date] = []
    silent = 0
    last = assigned.day

    def unblock(d: date):
        nonlocal blocked_at, held
        if blocked_at:
            if blocked_at <= due:
                held += (d - blocked_at).days
            blocked_at = None
    for e in ev:
        d = e.day
        by_lead = (e.action == "accepted" and e.status == "in_progress") or e.action in ("status", "comment")
        if by_lead and e.actor.lower() != assigned.actor.lower() and responded is None:
            responded = d
        if by_lead:
            if reported is None and responded:
                silent += max(0, (d - max(last, responded)).days - QUIET)
            last = d
            touched.append(d)
        if e.action == "status" or (e.action == "accepted" and e.status == "in_progress"):
            if e.status != "blocked":
                unblock(d)
            if e.status in REPORTED:
                reported = reported or d
            else:
                reported = None             # the lead took the report back
                if e.status == "blocked" and not blocked_at:
                    blocked_at = d
                    late_block = late_block or d > due
        elif (e.action == "sent_back" and e.status == "in_progress") or e.action == "external_open":
            if reported:
                waited += (d - reported).days
            returns += 1
            decided, reported, last = True, None, d
        elif e.action in ("signed_off", "external_closed", "completed") or (e.action == "accepted" and e.status in REPORTED):
            decided = True
    if not reported:
        unblock(as_of)
        if due > as_of or (due == as_of and not ended):
            return None
    paused = waited + min(held, BLOCK_CAP)
    late = max(0, ((reported or as_of) - due).days - paused)
    if not reported and not late and not paused:
        late = 1
    if not reported and responded:
        silent += max(0, (as_of - max(last, responded)).days - QUIET)
    why = []
    on_time = _share(1 - late / LATE_ZERO)
    if late:
        why.append("%s %s" % (_n(late), "late" if reported else "overdue, not reported"))
    right = {0: 1.0, 1: 0.5}.get(returns, 0.0) if decided else None
    if returns:
        why.append("sent back %s" % ("once" if returns == 1 else "%d times" % returns))
    took = workdays(assigned.day, responded or as_of)
    response = _share(1 - (took - RESPONSE_FREE) / (RESPONSE_ZERO - RESPONSE_FREE)) if responded or took > RESPONSE_FREE else None
    if response is not None and response < 1:
        why.append("%s to respond" % _n(took, "working day") if responded else "no response after %s" % _n(took, "working day"))
    current = None
    if responded:
        active = max(1, ((reported or as_of) - responded).days - waited)
        current = _share(1 - silent / active) * (0.5 if late_block else 1)
        if silent > 0:
            why.append("%s without an update" % _n(silent + QUIET))
        if late_block:
            why.append("blocked only after the date")
    # The risk team had to chase it (shown on the scorecard; it does not change the score's weights).
    chased = sum(1 for e in ev if e.action == "chased")
    if chased:
        why.append("chased %s" % ("once" if chased == 1 else "%d times" % chased))
    return {"finished": reported.isoformat() if reported else None, "late": late, "returns": returns, "paused": paused, "why": why, "chased": chased,
            "on_time": on_time, "right": right, "response": response, "current": current, "left": 1.0 if reported else on_time}


# ── recognition ──────────────────────────────────────────────────────

IMPROVED = 10                   # points up on the period before, at least, to be "most improved"
UNIT = {"quarter": "quarter", "half": "half year", "year": "year"}


def badges(agg: dict | None, *, kind: str = "quarter", streak: int = 0, chased: int = 0, top: bool = False, improved: bool = False) -> list[dict]:
    """What a SWCI earned in a period. Only for a real score: never for too few items."""
    if not agg or agg.get("score") is None:
        return []
    unit, out = UNIT[kind], []
    if top:
        out.append({"key": "top", "label": "Top of the stream", "hint": "The highest score in its stream this %s" % unit})
    if improved:
        out.append({"key": "improved", "label": "Most improved", "hint": "Up the most in its stream on the %s before" % unit})
    if streak >= 2:
        out.append({"key": "streak", "label": "%d %ss on time" % (streak, unit) if kind != "half" else "%d half years on time" % streak,
                    "hint": "Nothing late %d %ss running, this one included" % (streak, unit)})
    if not agg.get("late") and not chased:
        out.append({"key": "clean", "label": "Clean sheet", "hint": "Nothing late, and never chased"})
    return out


# ── many items ───────────────────────────────────────────────────────

def grade(score: float | None) -> str | None:
    return None if score is None else next(g for lo, g in GRADES if score >= lo)


def aggregate(rows: list[dict]) -> dict:
    """rows: item() results plus ``weight`` and ``carry`` (overdue from an earlier period: only
    counts towards what is left overdue)."""
    own = [r for r in rows if not r["carry"]]
    parts, total, used = {}, 0.0, 0.0
    for k, _, w in PARTS:
        src = [r for r in (rows if k == "left" else own) if r[k] is not None]
        tw = sum(r["weight"] for r in src)
        v = sum(r["weight"] * r[k] for r in src) / tw if tw else None
        parts[k] = None if v is None else round(100 * v)
        if v is not None:
            total, used = total + w * v, used + w
    enough = len(own) >= MIN_ITEMS
    score = round(100 * total / used) if enough and used else None
    return {"score": score, "grade": grade(score), "items": len(own), "carried": len(rows) - len(own), "parts": parts,
            "late": sum(1 for r in own if r["late"]), "on_time_items": sum(1 for r in own if not r["late"])}
