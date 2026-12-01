"""Is an initiative going well? A verdict with its reasons, from facts only.

Finished = done, plus what the SWCI leads reported and only awaits sign-off or
verification. Expected = how much of the time between creation and the target
date has gone. Every verdict carries the sentences that led to it.
"""
from __future__ import annotations

from datetime import date, timedelta

BEHIND_RED, BEHIND_AMBER = 0.25, 0.10      # expected minus finished
OVERDUE_RED = BLOCKED_RED = 0.20           # share of the open items (and at least 2)
SOON_RED, SOON_AMBER = 14, 30              # days left with half or more not prioritised
QUIET_DAYS, RECENT_DAYS = 14, 7
LABEL = {"off": "Off track", "risk": "At risk", "good": "Looking good", "done": "Complete", "empty": "No rows yet"}
RANK = {"off": 0, "risk": 1, "good": 2, "done": 3, "empty": 4}


def _n(n: int, word: str = "item") -> str:
    return "%d %s%s" % (n, word, "" if n == 1 else "s")


def health(*, created: date, target: date | None, complete: bool, counts: dict[str, int], overdue: int,
           last_move: date | None, finished_recent: int, t0: date) -> dict:
    total, done = sum(counts.values()), counts.get("done", 0)
    fin = done + counts.get("signoff", 0) + counts.get("verify", 0)
    left = (target - t0).days if target else None
    expected = None
    if target and target > created:
        expected = min(1.0, max(0.0, (t0 - created).days / (target - created).days))
    out = {"finished": fin, "total": total, "finished_pct": round(100 * fin / total) if total else 0,
           "expected_pct": round(100 * expected) if expected is not None else None, "days_left": left}

    def verdict(v: str, why: list[str]) -> dict:
        return {**out, "health": v, "label": LABEL[v], "reasons": why}

    if complete:
        return verdict("done", ["Marked complete"])
    if not total:
        return verdict("empty", ["Add rows to track it"])
    if done == total:
        return verdict("done", ["All %s done" % _n(total)])
    still, blocked, unprio = total - fin, counts.get("blocked", 0), counts.get("unprioritised", 0)
    red, amber, good = [], [], []
    if left is not None and left < 0 and still:
        red.append("Target date passed %s ago" % _n(-left, "day"))
    if overdue:
        (red if overdue >= 2 and overdue >= OVERDUE_RED * still else amber).append("%s overdue" % _n(overdue))
    if blocked:
        (red if blocked >= 2 and blocked >= BLOCKED_RED * still else amber).append("%s blocked" % _n(blocked))
    if left is not None and 0 <= left <= SOON_AMBER and unprio * 2 >= total:
        (red if left <= SOON_RED else amber).append("%s left and %d of %d not prioritised" % (_n(left, "day"), unprio, total))
    if expected is not None and (left or 0) >= 0:
        gap = expected - fin / total
        s = "%d%% finished, %d%% expected by now" % (out["finished_pct"], out["expected_pct"])
        (red if gap >= BEHIND_RED else amber if gap >= BEHIND_AMBER else good).append(s)
    quiet = (t0 - max(last_move or created, created)).days
    if quiet >= QUIET_DAYS and still:
        amber.append("Nothing moved in %s" % _n(quiet, "day"))
    if finished_recent:
        good.append("%s finished in the last %d days" % (_n(finished_recent), RECENT_DAYS))
    if not overdue and not blocked:
        good.append("Nothing overdue or blocked")
    if fin == total:
        return verdict("good", ["Every item reported finished; %s to sign off or verify" % _n(fin - done)])
    if red:
        return verdict("off", red + amber)
    if amber:
        return verdict("risk", amber)
    return verdict("good", good + ([] if target else ["No target date, so there is no plan to compare with"]))


def recent_start(t0: date) -> date:
    return t0 - timedelta(days=RECENT_DAYS)
