"""Dependency wiring. The service container lives on ``app.state.services``;
``principal`` is the single auth seam (override it to plug in Entra ID or a
host portal's identity)."""
from __future__ import annotations

from dataclasses import dataclass

import re
from dataclasses import replace

from fastapi import Request

from app.core.errors import Forbidden, NotFound
from app.core.settings import Settings
from app.db.engine import Database
from app.security.principal import Principal
from app.services.analytics import Analytics
from app.services.application_service import ApplicationService
from app.services.meta_service import MetaService
from app.services.risk_service import RiskService
from app.services.view_service import ViewService
from app.services.import_service import ImportService
from app.services.user_service import UserService
from app.services.audit_query import AuditQuery
from app.services.notify_service import NotifyService
from app.services.email_group_service import EmailGroupService
from app.services.report_service import ReportService
from app.services.team_service import TeamService
from app.services.initiative_service import InitiativeService
from app.services.evidence_service import EvidenceService
from app.services.directory_service import DirectoryService
from app.services.approval_service import ApprovalService
from app.services.inbox import InboxService
from app.services.work_service import WorkService
from app.services.initiative_data import InitiativeData
from app.services.work_priority import WorkPriorities
from app.services.explorer import Explorer
from app.services.mailer import Mailer
from app.services import streams
from app.services.scores import Scores
from app.services.access import Access
from app.api.fast import FastLists
from app.services.team_view import TeamView
from app.services.config_service import ConfigService


@dataclass
class Services:
    settings: Settings
    db: Database
    meta: MetaService
    risks: RiskService
    apps: ApplicationService
    analytics: Analytics
    views: ViewService
    imports: ImportService
    users: UserService
    audit: AuditQuery
    notify: NotifyService
    email_groups: EmailGroupService
    reports: ReportService
    teams: TeamService
    initiatives: InitiativeService
    evidence: EvidenceService
    directory: DirectoryService
    approvals: ApprovalService = None
    inbox: InboxService = None
    work: WorkService = None
    idata: InitiativeData = None
    prio: WorkPriorities = None
    explorer: Explorer = None
    scores: Scores = None
    mailer: Mailer = None
    access: Access = None
    config: ConfigService = None
    team_view: TeamView = None
    fast: FastLists = None

    @classmethod
    def build(cls, settings: Settings, db: Database) -> "Services":
        config = ConfigService(db, settings)     # first: puts what is in the database onto the settings
        risks = RiskService(db, settings)
        inbox = InboxService(db)
        idata, prio = InitiativeData(db), WorkPriorities(db, settings)
        explorer = Explorer(db, idata, prio)
        users, teams = UserService(db, settings), TeamService(db)
        fast = FastLists(db)
        explorer.memo = fast.memo
        return cls(fast=fast, team_view=TeamView(db, explorer, prio), config=config, access=Access(db, teams, prio, users), settings=settings, db=db, meta=MetaService(db), risks=risks,
                   apps=ApplicationService(db, settings), analytics=Analytics(db, settings), views=ViewService(db),
                   imports=ImportService(db, settings, risks), users=users,
                   audit=AuditQuery(db), notify=NotifyService(db, settings),
                   email_groups=EmailGroupService(db),
                   reports=ReportService(db, settings, risks, Analytics(db, settings), explorer),
                   teams=teams, initiatives=InitiativeService(db),
                   evidence=EvidenceService(db, settings, risks),
                   directory=DirectoryService(db, settings),
                   approvals=ApprovalService(db, settings, risks), inbox=inbox,
                   idata=idata, prio=prio, explorer=explorer, scores=Scores(db, prio), mailer=Mailer(db, settings, prio),
                   work=WorkService(db, risks, lambda: ApprovalService(db, settings, risks), inbox))


def services(request: Request) -> Services:
    return request.app.state.services


# The only things the SWCI lead access level may call. Deny by default: a new
# endpoint is closed to them until it is added here.
SWCI_LEAD_MAY = [re.compile(p) for p in (
    r"GET /api/v1/me", r"GET /api/v1/meta", r"GET /api/v1/work/mine", r"GET /api/v1/work/items/\d+",
    r"POST /api/v1/work/items/\d+/report", r"POST /api/v1/work/items/\d+/ack",
    r"GET /api/v1/scores/mine", r"GET /api/v1/scores/\d+", r"POST /api/v1/scores/\d+/notes",
    r"GET /api/v1/inbox", r"GET /api/v1/inbox/count", r"POST /api/v1/inbox/read",
)]

# Risk team shares the risk-lead view (no endpoint allow-list). Assigning initiatives
# stays with risk/stream leads via can_define; assignees drive their own initiatives.


def _wall(request: Request, p: Principal) -> None:
    """Whatever the endpoint: an initiative, SWCI or stream in the path must be one the caller can see."""
    if streams.everything(p):
        return
    at = request.path_params
    own = (("iid", streams.sees_initiative), ("app_id", streams.sees_app), ("tid", streams.sees_stream))
    own = [(k, see) for k, see in own if at.get(k, "").isdigit() and len(at[k]) < 10 and (
        k != "tid" or request.url.path.startswith("/api/v1/teams/"))]
    if own:
        with request.app.state.services.db.read() as conn:
            for k, see in own:
                if not see(conn, p, int(at[k])):
                    raise NotFound("Not found, or it belongs to a stream you don't have access to.")


def principal(request: Request) -> Principal:
    p = getattr(request.state, "principal", None)
    if p is None:
        request.app.state.services.config.refresh(30)
        p = request.app.state.services.users.resolve(request.headers)
        call = "%s %s" % (request.method, request.url.path.rstrip("/"))
        if p.is_swci_lead and not any(m.fullmatch(call) for m in SWCI_LEAD_MAY):
            raise Forbidden("Your access level (SWCI lead) only covers the work assigned to your SWCIs.")
        chosen = request.headers.get("x-stream") or ""
        if chosen.isdigit() and len(chosen) < 10 and not p.is_swci_lead:
            p = replace(p, stream=int(chosen))
        _wall(request, p)
        request.state.principal = p
    return p
