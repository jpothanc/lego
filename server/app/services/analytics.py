"""Control Tower and Application 360 aggregates.

Everything is computed in SQL over the same filtered + scoped risk set the
Explorer uses, so a tile's count always equals the rows you get when you drill
down with the tile's filters.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

from sqlalchemy import and_, case, func, literal_column, or_, select, true
from sqlalchemy.engine import Connection

from app.core.context import today
from app.core.settings import Settings
from app.db.engine import Database
from app.db.tables import application, risk, risk_application, risk_snapshot
from app.security.principal import Principal
from app.services.meta_service import Lookups, load_lookups
from app.services.risk_query import RiskFilters, build_conditions, where_or_true

AGING_BUCKETS = [(0, 30, "0–30d"), (31, 90, "31–90d"), (91, 180, "91–180d"), (181, 365, "181–365d"), (366, None, "365d+")]


def _month_start(d: date) -> date:
    return d.replace(day=1)


def _add_months(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    return date(d.year + y, m + 1, 1)


class Analytics:
    def __init__(self, db: Database, settings: Settings):
        self.db = db
        self.settings = settings

    def summary(self, p: Principal, f: RiskFilters, *, include_apps: bool = True) -> dict:
        with self.db.read() as conn:
            lk = load_lookups(conn)
            where = where_or_true(build_conditions(self.db, lk, f, p))
            return self._summary(conn, lk, where, include_apps=include_apps)

    def _summary(self, conn: Connection, lk: Lookups, where, *, include_apps: bool) -> dict:
        t0 = today()
        open_codes = lk.open_statuses or ["__none__"]
        closed_codes = lk.closed_statuses or ["__none__"]
        is_open = risk.c.status_code.in_(open_codes)
        overdue = and_(is_open, risk.c.due_date < t0)
        top_sev = [s["code"] for s in lk.severities[:2]]  # highest two ranks: e.g. critical, high
        windows = sorted(set(self.settings.policy.due_windows))
        since30 = datetime.combine(t0 - timedelta(days=30), time.min)

        def cnt(cond):
            return func.sum(case((cond, 1), else_=0))

        kpi_cols = [
            func.count().label("total"),
            cnt(is_open).label("open"),
            cnt(overdue).label("overdue"),
            cnt(and_(is_open, or_(risk.c.remediation_owner.is_(None), risk.c.remediation_owner == ""))).label("unassigned"),
            cnt(and_(is_open, risk.c.due_date.is_(None))).label("no_due_date"),
            cnt(risk.c.closed_at >= since30).label("closed_30d"),
        ]
        for i, code in enumerate(top_sev):
            kpi_cols.append(cnt(and_(is_open, risk.c.severity_code == code)).label("sev_%d" % i))
        for w in windows:
            kpi_cols.append(cnt(and_(is_open, risk.c.due_date >= t0, risk.c.due_date <= t0 + timedelta(days=w)))
                            .label("due_%d" % w))
        k = conn.execute(select(*kpi_cols).select_from(risk).where(where)).mappings().one()
        kpis = {key: int(k[key] or 0) for key in ("total", "open", "overdue", "unassigned", "no_due_date", "closed_30d")}
        kpis["by_top_severity"] = [{"code": c, "label": lk.severity(c)["label"], "color": lk.severity(c)["color"],
                                    "open": int(k["sev_%d" % i] or 0)} for i, c in enumerate(top_sev)]
        kpis["due_windows"] = [{"days": w, "count": int(k["due_%d" % w] or 0)} for w in windows]

        # Average remediation time for items closed in the last 12 months.
        since365 = datetime.combine(t0 - timedelta(days=365), time.min)
        # Averaged in SQL (no rows shipped to Python).
        if self.db.is_sqlite:
            days = func.julianday(risk.c.closed_at) - func.julianday(risk.c.created_at)
        else:
            days = func.datediff(literal_column("minute"), risk.c.created_at, risk.c.closed_at) / 1440.0
        avg = conn.execute(select(func.avg(days)).where(
            where, risk.c.closed_at.isnot(None), risk.c.closed_at >= since365)).scalar()
        kpis["avg_days_to_close"] = round(float(avg), 1) if avg is not None else None
        if include_apps:
            kpis["applications"] = conn.execute(select(func.count()).select_from(application)).scalar()
            kpis["applications_with_open"] = conn.execute(
                select(func.count(func.distinct(risk_application.c.application_id)))
                .select_from(risk_application.join(risk, risk.c.id == risk_application.c.risk_id))
                .where(where, is_open)).scalar()

        def dist(col, labels: dict | None = None, colors: dict | None = None, only_open=True, limit=None):
            stmt = select(col.label("k"), func.count().label("n")).select_from(risk).where(where)
            if only_open:
                stmt = stmt.where(is_open)
            stmt = stmt.group_by(col).order_by(func.count().desc())
            if limit:
                stmt = stmt.limit(limit)
            out = []
            for r in conn.execute(stmt):
                key = r[0]
                out.append({"key": key, "label": (labels or {}).get(key, key or "Unassigned"),
                            "color": (colors or {}).get(key), "count": int(r[1])})
            return out

        sev_labels = {s["code"]: s["label"] for s in lk.severities}
        sev_colors = {s["code"]: s["color"] for s in lk.severities}
        by_severity = dist(risk.c.severity_code, sev_labels, sev_colors)
        rank = {s["code"]: s["rank"] for s in lk.severities}
        by_severity.sort(key=lambda x: -rank.get(x["key"], 0))
        by_status = dist(risk.c.status_code, {s["code"]: s["label"] for s in lk.statuses},
                         {s["code"]: s["color"] for s in lk.statuses}, only_open=False)
        order = {s["code"]: s["sort_order"] for s in lk.statuses}
        by_status.sort(key=lambda x: order.get(x["key"], 0))
        by_category = dist(risk.c.category_code, {c["code"]: c["label"] for c in lk.categories})
        by_owner = dist(risk.c.remediation_owner, limit=12)
        by_team = dist(risk.c.assigned_team_id, {t["id"]: t["name"] for t in lk.teams},
                       {t["id"]: t["color"] for t in lk.teams}, limit=12)
        for b in by_team:
            if b["key"] is None:
                b["label"] = "No stream"

        # Aging of open items and how late overdue items are. Bucket edges are
        # turned into date thresholds once, so each row is a cheap comparison;
        # both series come from a single scan.
        def raised_before(days: int):  # age >= days  <=>  created on/before (today - days)
            return risk.c.created_at < datetime.combine(t0 - timedelta(days=days - 1), time.min) if days > 0 else true()

        def due_before(days: int):     # late >= days <=>  due on/before (today - days)
            return risk.c.due_date <= t0 - timedelta(days=days)
        late_buckets = [(1, 30, "1–30d late"), (31, 90, "31–90d late"), (91, None, "90d+ late")]
        bcols = []
        for lo, hi, _ in AGING_BUCKETS:
            cond = raised_before(lo) if hi is None else and_(raised_before(lo), ~raised_before(hi + 1))
            bcols.append(cnt(and_(is_open, cond)).label("b_%d" % lo))
        for lo, hi, _ in late_buckets:
            cond = due_before(lo) if hi is None else and_(due_before(lo), ~due_before(hi + 1))
            bcols.append(cnt(and_(is_open, risk.c.due_date.isnot(None), cond)).label("l_%d" % lo))
        b = conn.execute(select(*bcols).select_from(risk).where(where)).mappings().one()
        aging = [{"label": label, "count": int(b["b_%d" % lo] or 0)} for lo, hi, label in AGING_BUCKETS]
        overdue_aging = [{"label": label, "count": int(b["l_%d" % lo] or 0)} for lo, hi, label in late_buckets]

        trend = self._open_closed_trend(conn, where, closed_codes)

        # Likelihood × impact heat maps of open risks (inherent and residual),
        # plus how much of the open book is scored and what acceptances are ending.
        def matrix(l_col, i_col):
            cells = [{"likelihood": int(r[0]), "impact": int(r[1]), "count": int(r[2])} for r in conn.execute(
                select(l_col, i_col, func.count()).select_from(risk)
                .where(where, is_open, l_col.isnot(None), i_col.isnot(None)).group_by(l_col, i_col))]
            return cells
        s = conn.execute(select(
            cnt(and_(is_open, risk.c.inherent_score.isnot(None))).label("scored"),
            cnt(and_(is_open, risk.c.inherent_score >= 15)).label("high_inherent"),
            cnt(and_(is_open, risk.c.residual_score >= 15)).label("high_residual"),
            cnt(and_(risk.c.accepted_until.isnot(None), risk.c.accepted_until <= t0 + timedelta(days=30))).label("acc30"),
            cnt(risk.c.accepted_until.isnot(None)).label("accepted"),
        ).select_from(risk).where(where)).mappings().one()
        kpis["scored_open"] = int(s["scored"] or 0)
        kpis["high_inherent"] = int(s["high_inherent"] or 0)
        kpis["high_residual"] = int(s["high_residual"] or 0)
        kpis["accepted"] = int(s["accepted"] or 0)
        kpis["acceptances_ending_30d"] = int(s["acc30"] or 0)
        scoring = {"inherent": matrix(risk.c.likelihood, risk.c.impact),
                   "residual": matrix(risk.c.residual_likelihood, risk.c.residual_impact)}

        out = {
            "as_of": t0.isoformat(),
            "kpis": kpis,
            "by_severity": by_severity,
            "by_status": by_status,
            "by_category": by_category,
            "by_owner": by_owner,
            "by_team": by_team,
            "aging": aging,
            "overdue_aging": overdue_aging,
            "trend": trend,
            "scoring": scoring,
            "upcoming": self._upcoming(conn, lk, where, is_open),
        }
        if include_apps:
            out["by_application"] = self._by_application(conn, lk, where, is_open, overdue)
        return out

    def _month_parts(self, col) -> list:
        """GROUP BY parts for a calendar month. Plain columns, no bound
        parameters: SQL Server rejects GROUP BY expressions whose parameters
        differ from the SELECT list's (error 8120)."""
        if self.db.is_sqlite:
            return [func.strftime("%Y-%m", col)]
        return [func.year(col), func.month(col)]

    def _open_closed_trend(self, conn: Connection, where, closed_codes) -> list[dict]:
        """Raised vs closed per month for the last 12 months, plus the open
        backlog and overdue count at each month end.

        Backlog uses running totals: open at end of month m = everything raised
        before the end minus everything closed before the end. Raised/closed
        per month are two GROUP BYs; only the overdue series needs per-month
        conditions (12 instead of 48), all in one scan."""
        t0 = today()
        start = _add_months(_month_start(t0), -11)
        months = [_add_months(start, i) for i in range(12)]
        w0 = datetime.combine(start, time.min)

        def key_of(d: date):
            return (d.strftime("%Y-%m"),) if self.db.is_sqlite else (d.year, d.month)

        def cnt(cond):
            return func.sum(case((cond, 1), else_=0))
        ends = []
        for m in months:
            m_end = min(_add_months(m, 1) - timedelta(days=1), t0)
            ends.append((m_end, datetime.combine(m_end + timedelta(days=1), time.min)))
        cols = [cnt(risk.c.created_at < w0).label("base_c"), cnt(risk.c.closed_at < w0).label("base_x")]
        for i, (m_end, end_x) in enumerate(ends):
            still_open = and_(risk.c.created_at < end_x, or_(risk.c.closed_at.is_(None), risk.c.closed_at >= end_x))
            cols.append(cnt(and_(still_open, risk.c.due_date < m_end)).label("d%d" % i))
        agg = conn.execute(select(*cols).select_from(risk).where(where)).mappings().one()

        def per_month(col):
            parts = self._month_parts(col)
            return {tuple(r[:-1]): int(r[-1]) for r in conn.execute(
                select(*parts, func.count()).select_from(risk).where(where, col >= w0).group_by(*parts))}
        raised, closed = per_month(risk.c.created_at), per_month(risk.c.closed_at)

        out, cum_c, cum_x = [], int(agg["base_c"] or 0), int(agg["base_x"] or 0)
        for i, m in enumerate(months):
            r, x = raised.get(key_of(m), 0), closed.get(key_of(m), 0)
            cum_c += r
            cum_x += x
            out.append({"month": m.strftime("%Y-%m"), "raised": r, "closed": x,
                        "open": cum_c - cum_x, "overdue": int(agg["d%d" % i] or 0)})
        return out

    def _upcoming(self, conn: Connection, lk: Lookups, where, is_open, limit: int = 12) -> list[dict]:
        t0 = today()
        rows = conn.execute(
            select(risk.c.id, risk.c.risk_key, risk.c.title, risk.c.severity_code, risk.c.status_code,
                   risk.c.due_date, risk.c.remediation_owner)
            .where(where, is_open, risk.c.due_date.isnot(None))
            .order_by(risk.c.due_date, risk.c.id).limit(limit)).mappings()
        return [{"id": r["id"], "risk_key": r["risk_key"], "title": r["title"], "severity_code": r["severity_code"],
                 "status_code": r["status_code"], "due_date": r["due_date"].isoformat(),
                 "days_to_due": (r["due_date"] - t0).days, "remediation_owner": r["remediation_owner"]} for r in rows]

    def _by_application(self, conn: Connection, lk: Lookups, where, is_open, overdue, limit: int = 15) -> dict:
        """Top applications by open risk, plus a severity heatmap for them."""
        j = risk_application.join(risk, risk.c.id == risk_application.c.risk_id) \
            .join(application, application.c.id == risk_application.c.application_id)
        top = conn.execute(
            select(application.c.id, application.c.swci, application.c.name,
                   func.count().label("open"),
                   func.sum(case((overdue, 1), else_=0)).label("overdue"))
            .select_from(j).where(where, is_open)
            .group_by(application.c.id, application.c.swci, application.c.name)
            .order_by(func.count().desc(), application.c.swci).limit(limit)).mappings().all()
        ids = [r["id"] for r in top]
        cells = []
        if ids:
            for r in conn.execute(
                select(risk_application.c.application_id, risk.c.severity_code, func.count())
                .select_from(j).where(where, is_open, risk_application.c.application_id.in_(ids))
                .group_by(risk_application.c.application_id, risk.c.severity_code)):
                cells.append({"application_id": r[0], "severity_code": r[1], "count": int(r[2])})
        return {
            "applications": [{"id": r["id"], "swci": r["swci"], "name": r["name"],
                              "open": int(r["open"]), "overdue": int(r["overdue"] or 0)} for r in top],
            "severities": [{"code": s["code"], "label": s["label"], "color": s["color"]} for s in lk.severities],
            "cells": cells,
        }

    # ── snapshots ────────────────────────────────────────────────────

    def take_snapshot(self, on: date | None = None) -> int:
        """Record today's state of every risk (idempotent per day)."""
        from sqlalchemy import delete, insert
        d = on or today()
        with self.db.begin() as conn:
            lk = load_lookups(conn)
            open_codes = set(lk.open_statuses)
            conn.execute(delete(risk_snapshot).where(risk_snapshot.c.snapshot_date == d))
            rows = conn.execute(select(risk.c.id, risk.c.status_code, risk.c.severity_code,
                                       risk.c.category_code, risk.c.due_date)).all()
            payload = [{"snapshot_date": d, "risk_id": r[0], "status_code": r[1], "severity_code": r[2],
                        "category_code": r[3], "is_open": r[1] in open_codes,
                        "is_overdue": bool(r[1] in open_codes and r[4] and r[4] < d), "due_date": r[4]} for r in rows]
            if payload:
                conn.execute(insert(risk_snapshot), payload)
            return len(payload)
