"""Request bodies. Handlers call ``model_dump(exclude_unset=True)`` so PATCH
semantics are preserved: a field you don't send is a field you don't change."""
from __future__ import annotations

from datetime import date
from typing import Any, Optional

from pydantic import BaseModel, Field


class Body(BaseModel):
    model_config = {"extra": "forbid"}

    def data(self) -> dict:
        return self.model_dump(exclude_unset=True, mode="json")


class RiskCreate(Body):
    title: str
    description: Optional[str] = None
    category_code: str
    severity_code: str
    risk_owner: Optional[str] = None
    remediation_owner: Optional[str] = None
    remediation_plan: Optional[str] = None
    due_date: Optional[date] = None
    source_ref: Optional[str] = None
    assigned_team_id: Optional[int] = None
    likelihood: Optional[int] = Field(None, ge=1, le=5)
    impact: Optional[int] = Field(None, ge=1, le=5)
    residual_likelihood: Optional[int] = Field(None, ge=1, le=5)
    residual_impact: Optional[int] = Field(None, ge=1, le=5)
    application_ids: list[int] = Field(..., description="First id is the primary SWCI")
    tags: list[str] = []
    initiative_ids: list[int] = []
    attributes: dict[str, Any] = {}


class RiskUpdate(Body):
    version: int
    reason: Optional[str] = Field(None, description="Required when pushing the due date out")
    title: Optional[str] = None
    description: Optional[str] = None
    category_code: Optional[str] = None
    severity_code: Optional[str] = None
    risk_owner: Optional[str] = None
    remediation_owner: Optional[str] = None
    remediation_plan: Optional[str] = None
    due_date: Optional[date] = None
    source_ref: Optional[str] = None
    assigned_team_id: Optional[int] = None
    likelihood: Optional[int] = Field(None, ge=1, le=5)
    impact: Optional[int] = Field(None, ge=1, le=5)
    residual_likelihood: Optional[int] = Field(None, ge=1, le=5)
    residual_impact: Optional[int] = Field(None, ge=1, le=5)
    application_ids: Optional[list[int]] = None
    tags: Optional[list[str]] = None
    initiative_ids: Optional[list[int]] = None
    attributes: Optional[dict[str, Any]] = None


class EvidenceLinkIn(Body):
    label: str
    url: str


class EvidenceLinksIn(Body):
    links: list[EvidenceLinkIn]


class Transition(Body):
    to_status: str
    version: int
    reason: Optional[str] = None
    evidence: Optional[str] = None  # legacy free-text / single note
    evidence_links: list[EvidenceLinkIn] = []
    approver: Optional[str] = Field(None, description="Required when the step needs four-eyes approval")
    expires_on: Optional[date] = Field(None, description="Required when the step has an end date (acceptance)")


class BulkSet(Body):
    assigned_team_id: Optional[int] = None
    category_code: Optional[str] = None
    severity_code: Optional[str] = None
    risk_owner: Optional[str] = None
    remediation_owner: Optional[str] = None
    due_date: Optional[date] = None


class BulkUpdate(Body):
    ids: list[int]
    set: BulkSet = BulkSet()
    add_tags: list[str] = []
    remove_tags: list[str] = []
    reason: Optional[str] = None

    def data(self) -> dict:
        d = super().data()
        d["set"] = self.set.data()
        return d


class Comment(Body):
    body: str


class ApplicationIn(Body):
    version: Optional[int] = None
    reason: Optional[str] = None
    swci: Optional[str] = None
    name: Optional[str] = None
    description: Optional[str] = None
    owner: Optional[str] = None
    engineering_team: Optional[str] = None
    business_area: Optional[str] = None
    region: Optional[str] = None
    criticality: Optional[str] = None
    lifecycle: Optional[str] = None
    stream_id: Optional[int] = None
    attributes: Optional[dict[str, Any]] = None


class AppStreamIn(Body):
    application_ids: list[int]
    stream_id: Optional[int] = None
    move_risks: str = "unassigned"


class LookupIn(Body):
    code: Optional[str] = None
    label: Optional[str] = None
    description: Optional[str] = None
    sort_order: Optional[int] = None
    active: Optional[bool] = None
    rank: Optional[int] = None
    color: Optional[str] = None
    sla_days: Optional[int] = None
    is_open: Optional[bool] = None
    is_closed: Optional[bool] = None
    is_initial: Optional[bool] = None


class TransitionIn(Body):
    from_status: str
    to_status: str
    label: Optional[str] = None
    permission: Optional[str] = None
    requires_reason: bool = False
    requires_evidence: bool = False
    requires_approval: bool = False
    requires_expiry: bool = False


class TagIn(Body):
    code: Optional[str] = None
    label: Optional[str] = None
    color: Optional[str] = None
    description: Optional[str] = None
    active: Optional[bool] = None


class InitiativeIn(Body):
    version: Optional[int] = None
    code: Optional[str] = None
    name: Optional[str] = None
    note: Optional[str] = None
    priority: Optional[int] = Field(None, ge=1, le=4)
    target_date: Optional[date] = None
    color: Optional[str] = None
    active: Optional[bool] = None
    sort_order: Optional[int] = None


class FieldIn(Body):
    version: Optional[int] = None
    entity: Optional[str] = None
    key: Optional[str] = None
    label: Optional[str] = None
    help_text: Optional[str] = None
    data_type: Optional[str] = None
    required: Optional[bool] = None
    default_value: Any = None
    validation: Optional[dict[str, Any]] = None
    options: Optional[list[dict[str, Any]]] = None
    categories: Optional[list[str]] = None
    sort_order: Optional[int] = None
    searchable: Optional[bool] = None
    filterable: Optional[bool] = None
    show_in_grid: Optional[bool] = None
    active: Optional[bool] = None


class ViewIn(Body):
    name: Optional[str] = None
    surface: Optional[str] = None
    definition: Optional[dict[str, Any]] = None
    shared: Optional[bool] = None


class ImportIn(Body):
    filename: Optional[str] = None
    headers: list[str]
    rows: list[list[str]]
    mapping: dict[str, str]
    duplicate_mode: str = "skip"


class ListIn(Body):
    key: Optional[str] = None
    label: Optional[str] = None
    description: Optional[str] = None
    strict: Optional[bool] = None


class ListItemIn(Body):
    value: Optional[str] = None
    label: Optional[str] = None
    color: Optional[str] = None
    sort_order: Optional[int] = None
    active: Optional[bool] = None


class ReorderIn(Body):
    codes: Optional[list[str]] = None
    ids: Optional[list[int]] = None


class UserIn(Body):
    version: Optional[int] = None
    user_id: Optional[str] = None
    display_name: Optional[str] = None
    email: Optional[str] = None
    role: Optional[str] = None
    active: Optional[bool] = None


class RolePermsIn(Body):
    permissions: list[str]


class NotifySettingsIn(Body):
    version: Optional[int] = None
    enabled: Optional[bool] = None
    base_url: Optional[str] = None
    email_enabled: Optional[bool] = None
    sendmail_path: Optional[str] = None
    from_address: Optional[str] = None
    teams_enabled: Optional[bool] = None
    teams_webhook_url: Optional[str] = None


class NotifyRuleIn(Body):
    version: Optional[int] = None
    rule_key: Optional[str] = None
    name: Optional[str] = None
    kind: Optional[str] = None
    days: Optional[int] = None
    min_days_overdue: Optional[int] = None
    channels: Optional[list[str]] = None
    recipients: Optional[list[str]] = None
    also_notify: Optional[list[str]] = None
    email_groups: Optional[list[str]] = None
    severities: Optional[list[str]] = None
    categories: Optional[list[str]] = None
    cooldown_days: Optional[int] = None
    sort_order: Optional[int] = None
    active: Optional[bool] = None


class NotifyRunIn(Body):
    dry_run: bool = True
    force: bool = False


class EmailGroupIn(Body):
    version: Optional[int] = None
    group_key: Optional[str] = None
    name: Optional[str] = None
    description: Optional[str] = None
    active: Optional[bool] = None


class EmailGroupMemberIn(Body):
    kind: Optional[str] = None
    user_id: Optional[str] = None
    email: Optional[str] = None


class EmailGroupBulkIn(Body):
    """Paste many emails: one per line (commas/semicolons also fine)."""
    emails: Optional[str] = None  # free text
    text: Optional[str] = None    # alias


class ReportSendIn(Body):
    email_groups: list[str] = []
    dry_run: bool = False


class ReportScheduleIn(Body):
    version: Optional[int] = None
    template_id: Optional[int] = None
    name: Optional[str] = None
    cadence: Optional[str] = None
    weekday: Optional[int] = None
    hour_local: Optional[int] = None
    email_groups: Optional[list[str]] = None
    enabled: Optional[bool] = None


class TeamIn(Body):
    version: Optional[int] = None
    code: Optional[str] = None
    name: Optional[str] = None
    description: Optional[str] = None
    email: Optional[str] = None
    color: Optional[str] = None
    active: Optional[bool] = None
    members: Optional[list[str]] = None


class TeamMemberIn(Body):
    user_id: str
    role: str = "member"            # stream_lead | risk_lead | member
    display_name: Optional[str] = None   # creates the user (role User) when they don't exist yet
    email: Optional[str] = None


class InboxRead(Body):
    ids: Optional[list[int]] = None
    risk_id: Optional[int] = None


class Decision(Body):
    note: Optional[str] = None
