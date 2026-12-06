"""Usage: who uses Lego, where they go, for how long, and which features they use (Administration > Usage).

The browser records three things (client lib/usage.svelte.ts) and sends them in small batches:
  view    a screen was opened (its route, with ?tab= when the screen has tabs)
  beat    one active minute: the tab was visible and someone clicked, typed or scrolled in that minute
  feature a dialog opened, a right-click action chosen, a grid copied or exported
Password sign-ins are recorded here as ``signin``. Changes people make come from the audit log, so nothing is kept twice.
Admins read it; nothing is recorded while an Admin views Lego as someone else.
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime, timedelta

from sqlalchemy import delete, func, insert, literal_column, select

from app.core.context import utcnow
from app.core.errors import NotFound, ValidationFailed, field_error
from app.db.tables import app_user, audit_event, usage_event
from app.security.principal import Principal

KINDS = ("view", "beat", "feature")
USAGE_DAYS = 400            # kept this long, then removed (purge)
ONLINE_MIN = 5              # seen in the last few minutes = online
MAX_BATCH = 200
PERIODS = (1, 7, 30, 90, 365)
_SPACES = re.compile(r"\s+")


def _clip(v, n: int) -> str | None:
    s = _SPACES.sub(" ", str(v or "")).strip()
    return s[:n] or None


def _iso(d: datetime | None) -> str | None:
    return d.isoformat() + "Z" if d else None


class Usage:
    def __init__(self, db):
        self.db = db

    # ── recording ────────────────────────────────────────────────────
    def record(self, p: Principal, body: dict) -> dict:
        """A batch from one browser tab: {visit, events: [{kind, screen, name, ago_ms}]}."""
        if p.viewed_by:                           # an Admin looking as someone else: not their use
            return {"saved": 0}
        events = body.get("events") or []
        if not isinstance(events, list) or len(events) > MAX_BATCH:
            raise ValidationFailed("At most %d events at a time." % MAX_BATCH, [field_error("events", "too many")])
        now, uid, visit = utcnow(), p.user_id.lower(), _clip(body.get("visit"), 40)
        rows, beats = [], 0
        for e in events:
            if not isinstance(e, dict) or e.get("kind") not in KINDS:
                continue
            if e["kind"] == "beat":
                beats += 1
                if beats > 10:                    # a tab can't have been active for more minutes than it waited
                    continue
            try:
                ago = min(max(int(e.get("ago_ms") or 0), 0), 6 * 3600 * 1000)
            except (TypeError, ValueError):
                ago = 0
            rows.append({"at": now - timedelta(milliseconds=ago), "user_id": uid, "visit": visit, "kind": e["kind"],
                         "screen": _clip(e.get("screen"), 120), "name": _clip(e.get("name"), 160)})
        if rows:
            with self.db.begin() as conn:
                conn.execute(insert(usage_event), rows)
        return {"saved": len(rows)}

    @staticmethod
    def signed_in(conn, user_id: str) -> None:
        conn.execute(insert(usage_event).values(at=utcnow(), user_id=user_id.lower(), kind="signin"))

    def purge(self) -> int:
        with self.db.begin() as conn:
            return conn.execute(delete(usage_event).where(usage_event.c.at < utcnow() - timedelta(days=USAGE_DAYS))).rowcount or 0

    # ── reading ──────────────────────────────────────────────────────
    @staticmethod
    def _hour(conn):
        """The hour an event fell in, as text 'YYYY-MM-DD HH' (UTC): counted by the database, placed in local time here."""
        # Plain SQL, no bound values: SQL Server will only group by an expression written exactly as selected.
        if conn.dialect.name == "mssql":
            return literal_column("CONVERT(varchar(13), [at], 120)")
        return literal_column("strftime('%Y-%m-%d %H', at)")

    @staticmethod
    def _local(hour: str, tz: int) -> datetime:
        return datetime.strptime(hour, "%Y-%m-%d %H") - timedelta(minutes=tz)

    def report(self, p: Principal, days: int = 30, tz: int = 0) -> dict:
        """Everything on the Usage screen for the last ``days`` (1 = today, local). tz: the browser's
        getTimezoneOffset(), so days and hours are the reader's own."""
        p.require("admin.users")
        days = days if days in PERIODS else 30
        now = utcnow()
        local_now = now - timedelta(minutes=tz)
        start_local = datetime(local_now.year, local_now.month, local_now.day) - timedelta(days=days - 1)
        since = start_local + timedelta(minutes=tz)
        with self.db.read() as conn:
            hour = self._hour(conn).label("h")
            per = conn.execute(select(usage_event.c.user_id, usage_event.c.kind, hour, func.count().label("n"))
                               .where(usage_event.c.at >= since, usage_event.c.kind.in_(("view", "beat", "feature")))
                               .group_by(usage_event.c.user_id, usage_event.c.kind, hour)).all()
            people = {r.user_id.lower(): r for r in conn.execute(select(app_user.c.user_id, app_user.c.display_name, app_user.c.role,
                                                                          app_user.c.active, app_user.c.last_seen_at, app_user.c.created_at))}
            signin = dict(conn.execute(select(usage_event.c.user_id, func.max(usage_event.c.at)).where(usage_event.c.kind == "signin")
                                       .group_by(usage_event.c.user_id)).all())
            last = dict(conn.execute(select(usage_event.c.user_id, func.max(usage_event.c.at)).group_by(usage_event.c.user_id)).all())
            first = dict(conn.execute(select(usage_event.c.user_id, func.min(usage_event.c.at)).group_by(usage_event.c.user_id)).all())
            recent = conn.execute(select(usage_event.c.user_id, usage_event.c.at, usage_event.c.screen, usage_event.c.visit)
                                  .where(usage_event.c.at >= now - timedelta(minutes=ONLINE_MIN), usage_event.c.kind.in_(("view", "beat")))
                                  .order_by(usage_event.c.at)).all()
            today_start = datetime(local_now.year, local_now.month, local_now.day) + timedelta(minutes=tz)
            started = dict(conn.execute(select(usage_event.c.user_id, func.min(usage_event.c.at))
                                        .where(usage_event.c.at >= today_start).group_by(usage_event.c.user_id)).all())
            screens = conn.execute(select(usage_event.c.screen, usage_event.c.kind, func.count().label("n"),
                                          func.count(func.distinct(usage_event.c.user_id)).label("u"), func.max(usage_event.c.at).label("last"))
                                   .where(usage_event.c.at >= since, usage_event.c.kind.in_(("view", "beat")))
                                   .group_by(usage_event.c.screen, usage_event.c.kind)).all()
            feats = conn.execute(select(usage_event.c.name, func.count().label("n"), func.count(func.distinct(usage_event.c.user_id)).label("u"),
                                        func.max(usage_event.c.at).label("last"))
                                 .where(usage_event.c.at >= since, usage_event.c.kind == "feature").group_by(usage_event.c.name)).all()
            acts = conn.execute(select(audit_event.c.entity_type, audit_event.c.action, func.count().label("n"),
                                       func.count(func.distinct(audit_event.c.actor)).label("u"), func.max(audit_event.c.occurred_at).label("last"))
                                .where(audit_event.c.occurred_at >= since).group_by(audit_event.c.entity_type, audit_event.c.action)).all()
            changes = dict(conn.execute(select(func.lower(audit_event.c.actor), func.count()).where(audit_event.c.occurred_at >= since)
                                        .group_by(func.lower(audit_event.c.actor))).all())

        # Per person and per local day / hour, from the hourly counts.
        day_keys = [(start_local + timedelta(days=i)).date().isoformat() for i in range(days)]
        mins: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        views, used = defaultdict(int), defaultdict(int)
        day_users: dict[str, set] = defaultdict(set)
        day_views = defaultdict(int)
        heat = [[0] * 24 for _ in range(7)]       # Monday first
        for r in per:
            uid, at = r.user_id.lower(), self._local(r.h, tz)
            d = at.date().isoformat()
            if r.kind == "beat":
                mins[uid][d] += r.n
                heat[at.weekday()][at.hour] += r.n
                day_users[d].add(uid)
            elif r.kind == "view":
                views[uid] += r.n
                day_views[d] += r.n
                day_users[d].add(uid)
            else:
                used[uid] += r.n
                day_users[d].add(uid)
        online = {}
        for r in recent:                          # the last screen each one was on
            online[r.user_id.lower()] = {"at": r.at, "screen": r.screen}
        lc = lambda m: {k.lower(): v for k, v in m.items()}
        signin, last, first, started = lc(signin), lc(last), lc(first), lc(started)
        uids = set(people) | set(last)
        users = []
        for uid in uids:
            u = people.get(uid)
            if u is not None and not u.active and uid not in last:
                continue
            m = mins.get(uid, {})
            total = sum(m.values())
            seen = max([x for x in (last.get(uid), u.last_seen_at if u else None) if x], default=None)
            users.append({
                "user_id": uid, "display_name": u.display_name if u else uid, "role": u.role if u else None, "active": bool(u.active) if u else False,
                "online": uid in online, "screen": (online.get(uid) or {}).get("screen"),
                "last_seen": _iso(seen), "last_signin": _iso(signin.get(uid)), "first_seen": _iso(first.get(uid)),
                "minutes": total, "days_active": len([d for d in day_keys if m.get(d) or uid in day_users.get(d, ())]),
                "views": views.get(uid, 0), "features": used.get(uid, 0), "changes": int(changes.get(uid, 0)),
                "daily": [m.get(d, 0) for d in day_keys],
            })
        users.sort(key=lambda x: (not x["online"], -x["minutes"], x["display_name"].lower()))
        on = [{"user_id": x["user_id"], "display_name": x["display_name"], "role": x["role"], "screen": online[x["user_id"]]["screen"],
               "last_at": _iso(online[x["user_id"]]["at"]), "since": _iso(started.get(x["user_id"]))} for x in users if x["online"]]

        sc: dict[str, dict] = {}
        for r in screens:
            s = sc.setdefault(r.screen or "", {"screen": r.screen or "", "views": 0, "minutes": 0, "people": 0, "last": None})
            if r.kind == "view":
                s["views"], s["people"] = r.n, max(s["people"], r.u)
            else:
                s["minutes"], s["people"] = r.n, max(s["people"], r.u)
            s["last"] = max([x for x in (s["last"], r.last) if x], default=None)
        features = [{"name": r.name or "", "kind": (r.name or "").split(" · ")[0], "uses": r.n, "people": r.u, "last": _iso(r.last)} for r in feats]
        features += [{"name": "%s · %s" % (r.entity_type.replace("_", " ").capitalize(), r.action.replace("_", " ")), "kind": "Change",
                      "uses": r.n, "people": r.u, "last": _iso(r.last)} for r in acts]
        features.sort(key=lambda x: -x["uses"])
        total_min = sum(x["minutes"] for x in users)
        active = [x for x in users if x["minutes"] or x["views"] or x["features"]]
        today_key = day_keys[-1]
        return {
            "days": days, "since": _iso(since), "as_of": _iso(now), "day_keys": day_keys,
            "summary": {"online": len(on), "today": len(day_users.get(today_key, ())), "active": len(active),
                        "people": len([u for u in people.values() if u.active]), "minutes": total_min,
                        "per_person": round(total_min / len(active)) if active else 0,
                        "views": sum(day_views.values()), "features": sum(x["features"] for x in users), "changes": sum(changes.values())},
            "online": on, "users": users,
            "by_day": [{"day": d, "people": len(day_users.get(d, ())), "minutes": sum(m.get(d, 0) for m in mins.values()),
                        "views": day_views.get(d, 0)} for d in day_keys],
            "heat": heat,
            "screens": sorted([dict(s, last=_iso(s["last"])) for s in sc.values()], key=lambda s: -(s["views"] + s["minutes"])),
            "features": features,
        }

    def person(self, p: Principal, user_id: str, days: int = 30, tz: int = 0) -> dict:
        """One person: their visits (each browser tab's stay: when, how long, the screens in order), screens, features."""
        p.require("admin.users")
        days = days if days in PERIODS else 30
        uid = (user_id or "").strip().lower()
        now = utcnow()
        local_now = now - timedelta(minutes=tz)
        since = datetime(local_now.year, local_now.month, local_now.day) - timedelta(days=days - 1) + timedelta(minutes=tz)
        with self.db.read() as conn:
            u = conn.execute(select(app_user.c.user_id, app_user.c.display_name, app_user.c.role, app_user.c.last_seen_at)
                             .where(func.lower(app_user.c.user_id) == uid)).first()
            rows = conn.execute(select(usage_event.c.at, usage_event.c.kind, usage_event.c.screen, usage_event.c.name, usage_event.c.visit)
                                .where(func.lower(usage_event.c.user_id) == uid, usage_event.c.at >= since)
                                .order_by(usage_event.c.at).limit(50000)).all()
            changes = conn.execute(select(audit_event.c.occurred_at, audit_event.c.entity_type, audit_event.c.action)
                                   .where(func.lower(audit_event.c.actor) == uid, audit_event.c.occurred_at >= since)
                                   .order_by(audit_event.c.occurred_at.desc()).limit(300)).all()
            signins = [r[0] for r in conn.execute(select(usage_event.c.at).where(func.lower(usage_event.c.user_id) == uid, usage_event.c.kind == "signin")
                                                  .order_by(usage_event.c.at.desc()).limit(20))]
        if u is None and not rows:
            raise NotFound("No such person.")
        visits: dict[str, dict] = {}
        screens: dict[str, dict] = defaultdict(lambda: {"views": 0, "minutes": 0})
        feats: dict[str, int] = defaultdict(int)
        daily: dict[str, int] = defaultdict(int)
        heat = [[0] * 24 for _ in range(7)]       # their own week: active minutes by local weekday (Monday first) and hour
        for r in rows:
            if r.kind == "signin":
                continue
            key = r.visit or r.at.strftime("%Y-%m-%d")
            v = visits.setdefault(key, {"start": r.at, "end": r.at, "minutes": 0, "screens": [], "features": 0})
            v["end"] = r.at
            if r.kind == "view":
                screens[r.screen or ""]["views"] += 1
                if not v["screens"] or v["screens"][-1] != r.screen:
                    v["screens"].append(r.screen)
            elif r.kind == "beat":
                v["minutes"] += 1
                screens[r.screen or ""]["minutes"] += 1
                local = r.at - timedelta(minutes=tz)
                daily[local.date().isoformat()] += 1
                heat[local.weekday()][local.hour] += 1
            elif r.kind == "feature":
                v["features"] += 1
                feats[r.name or ""] += 1
        start_local = datetime(local_now.year, local_now.month, local_now.day) - timedelta(days=days - 1)
        day_keys = [(start_local + timedelta(days=i)).date().isoformat() for i in range(days)]
        vs = sorted(visits.values(), key=lambda v: v["start"], reverse=True)[:200]
        return {
            "user_id": uid, "display_name": u.display_name if u else uid, "role": u.role if u else None,
            "last_seen": _iso(max([x for x in (rows[-1].at if rows else None, u.last_seen_at if u else None) if x], default=None)),
            "signins": [_iso(x) for x in signins],
            "minutes": sum(daily.values()), "days_active": len([d for d in day_keys if daily.get(d)]),
            "day_keys": day_keys, "daily": [daily.get(d, 0) for d in day_keys], "heat": heat,
            "visits": [{"start": _iso(v["start"]), "end": _iso(v["end"]), "minutes": v["minutes"], "screens": v["screens"][:40],
                        "features": v["features"]} for v in vs],
            "screens": sorted([{"screen": k, **x} for k, x in screens.items()], key=lambda x: -(x["minutes"] + x["views"])),
            "features": sorted([{"name": k, "uses": n} for k, n in feats.items()], key=lambda x: -x["uses"]),
            "changes": [{"at": _iso(r.occurred_at), "what": "%s · %s" % (r.entity_type.replace("_", " ").capitalize(), r.action.replace("_", " "))} for r in changes],
        }
