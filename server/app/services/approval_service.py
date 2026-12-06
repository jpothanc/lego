"""Four-eyes approvals on lifecycle steps (e.g. risk acceptance), with expiry.

A transition flagged ``requires_approval`` doesn't happen immediately: it
becomes a pending request addressed to an approver who holds the step's
permission and is not the requester. Approving runs the transition (as the
approver, with the requester's reason/evidence) and, for steps that
``requires_expiry``, stamps ``risk.accepted_until``. ``expire_due`` sends
risks whose acceptance has lapsed back for review.
"""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import and_, func, insert, or_, select, update

from app.core.context import today, utcnow
from app.core.errors import Conflict, Forbidden, NotFound, ValidationFailed, field_error
from app.db.tables import app_user, risk, risk_approval, role_permission, team_member
from app.security.permissions import ROLE_ADMIN, ROLE_USER
from app.security import roles as levels
from app.security.principal import Principal
from app.services import audit
from app.services.inbox import notify
from app.services.meta_service import load_lookups

MAX_ACCEPT_DAYS = 730


def _out(r) -> dict:
    return {"id": r["id"], "risk_id": r["risk_id"], "risk_key": r.get("risk_key"), "risk_title": r.get("title"),
            "from_status": r["from_status"], "to_status": r["to_status"], "status": r["status"],
            "requested_by": r["requested_by"], "requested_at": r["requested_at"].isoformat() + "Z",
            "approver": r["approver"], "reason": r["reason"], "evidence": r["evidence"],
            "expires_on": r["expires_on"].isoformat() if r["expires_on"] else None,
            "decided_by": r["decided_by"], "decided_at": r["decided_at"].isoformat() + "Z" if r["decided_at"] else None,
            "decision_note": r["decision_note"]}


class ApprovalService:
    def __init__(self, db, settings, risks):
        self.db = db
        self.settings = settings
        self.risks = risks

    # ── who may approve ──────────────────────────────────────────────

    @staticmethod
    def stream_leads(conn, stream_id: int | None) -> dict[str, str]:
        """user_id (lower) -> stream_lead | risk_lead for the risk's stream."""
        if not stream_id:
            return {}
        return {r[0].lower(): r[1] for r in conn.execute(select(team_member.c.user_id, team_member.c.role).where(
            team_member.c.team_id == stream_id, team_member.c.role.in_(["stream_lead", "risk_lead"])))}

    def eligible(self, conn, permission: str | None, stream_id: int | None = None) -> list[dict]:
        """Who may approve: active users holding the step's permission (admins
        always do) plus the risk's stream leads. Stream leads are listed first."""
        user_role_has = permission is None or bool(conn.execute(select(role_permission.c.role).where(
            role_permission.c.role == ROLE_USER, role_permission.c.permission == permission)).first())
        roles = [ROLE_ADMIN] + ([ROLE_USER] if user_role_has else [])
        leads = self.stream_leads(conn, stream_id)
        conds = [levels.has_role(*roles)]
        if leads:
            conds.append(func.lower(app_user.c.user_id).in_(list(leads)))
        out = [{"user_id": r[0], "display_name": r[1], "stream_role": leads.get(r[0].lower())} for r in conn.execute(
            select(app_user.c.user_id, app_user.c.display_name)
            .where(app_user.c.active == True, or_(app_user.c.role != "swci_lead", app_user.c.extra_roles.isnot(None)), or_(*conds)).order_by(app_user.c.display_name))]  # noqa: E712
        rank = {"risk_lead": 0, "stream_lead": 1}
        out.sort(key=lambda u: rank.get(u["stream_role"], 2))
        return out

    def approvers_for(self, p: Principal, risk_id: int, to_status: str) -> list[dict]:
        with self.db.read() as conn:
            lk = load_lookups(conn)
            cur = self.risks._load_visible(conn, p, risk_id)
            t = next((x for x in lk.transitions_from(cur["status_code"]) if x["to_status"] == to_status), None)
            if not t:
                return []
            return [u for u in self.eligible(conn, t["permission"], cur.get("assigned_team_id"))
                    if u["user_id"].lower() != p.user_id.lower()]

    # ── request (called from RiskService.transition) ─────────────────

    @staticmethod
    def _expiry_errors(expires) -> tuple[date | None, list]:
        try:
            exp_date = date.fromisoformat(str(expires)[:10]) if expires else None
        except ValueError:
            exp_date = None
        if not exp_date:
            return None, [field_error("expires_on", "Choose the date this runs until")]
        if exp_date <= today():
            return None, [field_error("expires_on", "The date must be in the future")]
        if exp_date > today() + timedelta(days=MAX_ACCEPT_DAYS):
            return None, [field_error("expires_on", "At most %d days ahead — renew it later if needed" % MAX_ACCEPT_DAYS)]
        return exp_date, []

    def validate_expiry(self, expires) -> date:
        exp_date, errs = self._expiry_errors(expires)
        if errs:
            raise ValidationFailed("Please complete the required details.", errs)
        return exp_date

    def request_on(self, conn, lk, p: Principal, cur: dict, t: dict, payload: dict) -> dict:
        approver = (payload.get("approver") or "").strip().lower()
        errs = []
        exp_date = None
        if t.get("requires_expiry"):
            exp_date, errs = self._expiry_errors(payload.get("expires_on"))
        eligible = {u["user_id"].lower() for u in self.eligible(conn, t["permission"], cur.get("assigned_team_id"))}
        if not approver:
            errs.append(field_error("approver", "Choose who should approve this"))
        elif approver == p.user_id.lower():
            errs.append(field_error("approver", "You can't approve your own request — choose someone else"))
        elif approver not in eligible:
            errs.append(field_error("approver", "%s can't approve this step" % approver))
        if errs:
            raise ValidationFailed("Please complete the approval request.", errs)
        if conn.execute(select(risk_approval.c.id).where(risk_approval.c.risk_id == cur["id"],
                                                         risk_approval.c.status == "pending")).first():
            raise Conflict("This risk already has a pending approval request.")
        aid = conn.execute(insert(risk_approval).values(
            risk_id=cur["id"], from_status=cur["status_code"], to_status=t["to_status"], status="pending",
            requested_by=p.user_id, requested_at=utcnow(), approver=approver,
            reason=(payload.get("reason") or "").strip() or None, evidence=(payload.get("evidence") or "").strip() or None,
            expires_on=exp_date)).inserted_primary_key[0]
        to_label = (lk.status(t["to_status"]) or {}).get("label", t["to_status"])
        # Targeted notice first: it wins over the generic follower notice from audit.write.
        notify(conn, [approver], kind="approval_request", risk_id=cur["id"], actor=p.user_id,
               title="%s · approval needed: %s" % (cur["risk_key"], to_label),
               body="%s asks you to approve “%s”%s." % (p.user_id, cur["title"],
                                                         " until %s" % exp_date.isoformat() if exp_date else ""))
        audit.write(conn, actor=p.user_id, entity_type="risk", entity_id=cur["id"], action="approval_requested",
                    changes=[{"field": "status_code", "old": cur["status_code"], "new": t["to_status"]},
                             {"field": "approver", "old": None, "new": approver}]
                    + ([{"field": "accepted_until", "old": None, "new": exp_date.isoformat()}] if exp_date else []),
                    reason=payload.get("reason"))
        return {"approval_id": aid, "pending": True}

    # ── decide ───────────────────────────────────────────────────────

    def _load(self, conn, aid: int) -> dict:
        r = conn.execute(select(risk_approval, risk.c.risk_key, risk.c.title, risk.c.version)
                         .select_from(risk_approval.join(risk, risk.c.id == risk_approval.c.risk_id))
                         .where(risk_approval.c.id == aid)).mappings().first()
        if not r:
            raise NotFound("Approval request not found.")
        return dict(r)

    def _can_decide(self, conn, lk, p: Principal, a: dict) -> None:
        if a["status"] != "pending":
            raise Conflict("This request was already %s." % a["status"])
        if a["requested_by"].lower() == p.user_id.lower():
            raise Forbidden("You can't approve your own request.")
        t = next((x for x in lk.transitions_from(a["from_status"]) if x["to_status"] == a["to_status"]), None)
        perm = t["permission"] if t else None
        if perm and not p.can(perm):
            sid = conn.execute(select(risk.c.assigned_team_id).where(risk.c.id == a["risk_id"])).scalar()
            if p.user_id.lower() not in self.stream_leads(conn, sid):
                raise Forbidden("Only %s holders or this stream's leads can approve this step." % perm)

    def approve(self, p: Principal, aid: int, note: str | None = None) -> dict:
        with self.db.begin() as conn:
            lk = load_lookups(conn)
            a = self._load(conn, aid)
            self._can_decide(conn, lk, p, a)
            cur = self.risks._load_visible(conn, p, a["risk_id"])
            if cur["status_code"] != a["from_status"]:
                conn.execute(update(risk_approval).where(risk_approval.c.id == aid).values(
                    status="cancelled", decided_by=p.user_id, decided_at=utcnow(),
                    decision_note="Risk status changed since the request"))
                raise Conflict("The risk moved to another status since this was requested; the request was cancelled.")
            notify(conn, [a["requested_by"]], kind="approval_decision", risk_id=a["risk_id"], actor=p.user_id,
                   title="%s · your request was approved" % a["risk_key"], body=note)
            self.risks._execute_transition(conn, lk, p.user_id, cur, a["to_status"], reason=a["reason"],
                                           evidence=a["evidence"], link_items=None,
                                           extra={"accepted_until": a["expires_on"]} if a["expires_on"] else None,
                                           audit_extra=[{"field": "approved_by", "old": None, "new": p.user_id},
                                                        {"field": "requested_by", "old": None, "new": a["requested_by"]}])
            conn.execute(update(risk_approval).where(risk_approval.c.id == aid).values(
                status="approved", decided_by=p.user_id, decided_at=utcnow(), decision_note=note))
            audit.write(conn, actor=p.user_id, entity_type="risk", entity_id=a["risk_id"], action="approval_approved",
                        changes=[{"field": "approval", "old": "pending", "new": "approved"}], reason=note)
        return self.get(p, aid)

    def reject(self, p: Principal, aid: int, note: str | None) -> dict:
        if not (note or "").strip():
            raise ValidationFailed("Say why you're rejecting it.", [field_error("note", "A reason is required")])
        with self.db.begin() as conn:
            lk = load_lookups(conn)
            a = self._load(conn, aid)
            self._can_decide(conn, lk, p, a)
            conn.execute(update(risk_approval).where(risk_approval.c.id == aid).values(
                status="rejected", decided_by=p.user_id, decided_at=utcnow(), decision_note=note))
            notify(conn, [a["requested_by"]], kind="approval_decision", risk_id=a["risk_id"], actor=p.user_id,
                   title="%s · your request was rejected" % a["risk_key"], body=note)
            audit.write(conn, actor=p.user_id, entity_type="risk", entity_id=a["risk_id"], action="approval_rejected",
                        changes=[{"field": "approval", "old": "pending", "new": "rejected"}], reason=note)
        return self.get(p, aid)

    def cancel(self, p: Principal, aid: int) -> dict:
        with self.db.begin() as conn:
            a = self._load(conn, aid)
            if a["status"] != "pending":
                raise Conflict("This request was already %s." % a["status"])
            if a["requested_by"].lower() != p.user_id.lower() and not p.can("admin.meta"):
                raise Forbidden("Only the requester can cancel this request.")
            conn.execute(update(risk_approval).where(risk_approval.c.id == aid).values(
                status="cancelled", decided_by=p.user_id, decided_at=utcnow()))
            audit.write(conn, actor=p.user_id, entity_type="risk", entity_id=a["risk_id"], action="approval_cancelled",
                        changes=[{"field": "approval", "old": "pending", "new": "cancelled"}])
        return self.get(p, aid)

    # ── reads ────────────────────────────────────────────────────────

    def get(self, p: Principal, aid: int) -> dict:
        with self.db.read() as conn:
            a = self._load(conn, aid)
            self.risks._load_visible(conn, p, a["risk_id"])
            return _out(a)

    def for_risk(self, p: Principal, risk_id: int) -> list[dict]:
        with self.db.read() as conn:
            self.risks._load_visible(conn, p, risk_id)
            rows = conn.execute(select(risk_approval, risk.c.risk_key, risk.c.title)
                                .select_from(risk_approval.join(risk, risk.c.id == risk_approval.c.risk_id))
                                .where(risk_approval.c.risk_id == risk_id)
                                .order_by(risk_approval.c.requested_at.desc())).mappings()
            return [_out(dict(r)) for r in rows]

    def pending(self, conn, *, approver: str | None = None, requested_by: str | None = None) -> list[dict]:
        q = (select(risk_approval, risk.c.risk_key, risk.c.title, risk.c.severity_code)
             .select_from(risk_approval.join(risk, risk.c.id == risk_approval.c.risk_id))
             .where(risk_approval.c.status == "pending"))
        if approver:
            q = q.where(func.lower(risk_approval.c.approver) == approver.lower())
        if requested_by:
            q = q.where(func.lower(risk_approval.c.requested_by) == requested_by.lower())
        out = []
        for r in conn.execute(q.order_by(risk_approval.c.requested_at)).mappings():
            d = _out(dict(r))
            d["severity_code"] = r["severity_code"]
            out.append(d)
        return out

    # ── expiry ───────────────────────────────────────────────────────

    def expire_due(self, actor: str = "system:expiry") -> int:
        """Accepted/deferred risks whose end date has passed go back for review."""
        n = 0
        with self.db.begin() as conn:
            lk = load_lookups(conn)
            back_to = lk.initial_status
            rows = conn.execute(select(risk).where(risk.c.accepted_until.isnot(None),
                                                   risk.c.accepted_until < today())).mappings().all()
            for r in rows:
                cur = dict(r)
                if lk.status(cur["status_code"]) and lk.status(cur["status_code"])["is_open"]:
                    conn.execute(update(risk).where(risk.c.id == cur["id"]).values(accepted_until=None))
                    continue
                self.risks._execute_transition(
                    conn, lk, actor, cur, back_to, reason="Acceptance expired on %s" % cur["accepted_until"].isoformat(),
                    evidence=None, link_items=None, extra={"accepted_until": None}, action="acceptance_expired")
                n += 1
        return n
