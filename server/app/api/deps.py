"""Dependency wiring. The service container lives on ``app.state.services``;
``principal`` is the single auth seam (override it to plug in Entra ID or a
host portal's identity)."""
from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request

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

    @classmethod
    def build(cls, settings: Settings, db: Database) -> "Services":
        risks = RiskService(db, settings)
        inbox = InboxService(db)
        return cls(settings=settings, db=db, meta=MetaService(db), risks=risks,
                   apps=ApplicationService(db, settings), analytics=Analytics(db, settings), views=ViewService(db),
                   imports=ImportService(db, settings, risks), users=UserService(db, settings),
                   audit=AuditQuery(db), notify=NotifyService(db, settings),
                   email_groups=EmailGroupService(db),
                   reports=ReportService(db, settings, risks, Analytics(db, settings)),
                   teams=TeamService(db), initiatives=InitiativeService(db),
                   evidence=EvidenceService(db, settings, risks),
                   directory=DirectoryService(db, settings),
                   approvals=ApprovalService(db, settings, risks), inbox=inbox,
                   work=WorkService(db, risks, lambda: ApprovalService(db, settings, risks), inbox))


def services(request: Request) -> Services:
    return request.app.state.services


def principal(request: Request) -> Principal:
    p = getattr(request.state, "principal", None)
    if p is None:
        p = request.app.state.services.users.resolve(request.headers)
        request.state.principal = p
    return p
