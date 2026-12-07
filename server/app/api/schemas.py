"""Request bodies. Handlers call ``model_dump(exclude_unset=True)`` so PATCH
semantics are preserved: a field you don't send is a field you don't change."""
from __future__ import annotations

from datetime import date
from typing import Any, Optional, Union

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
    crew: Optional[str] = None          # a crew of the stream, by name
    crew_id: Optional[int] = None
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
    links: Optional[list[EvidenceLinkIn]] = None  # labeled http(s) links
    priority: Optional[int] = Field(None, ge=1, le=4)
    target_date: Optional[date] = None
    color: Optional[str] = None
    active: Optional[bool] = None
    stream_id: Optional[int] = None  # whose it is; null = shared by all streams (admins)
    owners: Optional[list[str]] = None  # risk team members (multi)
    owner: Optional[str] = None  # legacy single; mapped to owners
    email: Optional[bool] = None  # email new assignees or not; as set in Administration if omitted
    with_data: Optional[bool] = None  # clone: the rows too
    due_dates: Optional[str] = None  # clone with rows: none | keep | year (a year later)
    status: Optional[str] = None  # active | complete (prefer /complete and /reopen)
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
    login_name: Optional[str] = None
    display_name: Optional[str] = None
    email: Optional[str] = None
    role: Optional[str] = None
    extra_roles: Optional[list[str]] = None       # Admin and/or Risk team on top of role
    active: Optional[bool] = None


class ViewAsIn(Body):
    user_id: Optional[str] = Field(default=None, max_length=128)


class LoginIn(Body):
    login: str = Field(max_length=128)
    password: Optional[str] = Field(default=None, max_length=256)


class SetPasswordIn(Body):
    login: str = Field(max_length=128)
    password: str = Field(max_length=256)
    confirm: str = Field(max_length=256)


class ChangePasswordIn(Body):
    current: str = Field(max_length=256)
    password: str = Field(max_length=256)
    confirm: str = Field(max_length=256)


class RolePermsIn(Body):
    permissions: list[str]


class SettingsIn(Body):
    values: dict
    version: Optional[str] = None


class NotifySettingsIn(Body):
    version: Optional[int] = None
    enabled: Optional[bool] = None
    base_url: Optional[str] = None
    email_enabled: Optional[bool] = None
    sendmail_path: Optional[str] = None
    from_address: Optional[str] = None
    teams_enabled: Optional[bool] = None
    teams_webhook_url: Optional[str] = None
    mail_initiative: Optional[bool] = None
    mail_work: Optional[bool] = None
    mail_reminders: Optional[bool] = None
    remind_before: Optional[int] = None
    remind_every: Optional[int] = None
    remind_late_every: Optional[int] = None


class ClearData(Body):
    scope: str = "all"  # all | done
    count: int
    confirm: str  # the initiative's name


class MailTest(Body):
    to: str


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
    audiences: list[str] = []       # crew_leads | risk_leads | stream_leads | risk_team | swci_leads: each person only their rows (work reports)
    crews: list[str] = []           # only these crews' rows ("-" = SWCIs in no crew); [] = all
    streams: list[str] = []         # only these streams' rows (ids); [] = all
    person: Optional[str] = None    # email preview: that person's own email
    skip_empty: bool = True         # nothing to report: send nothing (the run says "skipped")


class ReportScheduleIn(Body):
    version: Optional[int] = None
    template_id: Optional[int] = None
    name: Optional[str] = None
    cadence: Optional[str] = None
    weekday: Optional[int] = None
    hour_local: Optional[int] = None
    days: Optional[list[int]] = None    # weekly: weekdays 0=Mon..6; monthly: days 1-31 (several allowed)
    hours: Optional[list[int]] = None   # times of day 0-23 (several allowed)
    skip_empty: Optional[bool] = None
    email_groups: Optional[list[str]] = None
    audiences: Optional[list[str]] = None
    crews: Optional[list[str]] = None
    streams: Optional[list[str]] = None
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
    role: str = "member"            # stream_admin | stream_lead | risk_lead | member
    display_name: Optional[str] = None   # creates the user (role User) when they don't exist yet
    email: Optional[str] = None


class CrewIn(Body):
    version: Optional[int] = None
    stream_id: Optional[int] = None     # on create only
    name: Optional[str] = None
    description: Optional[str] = None
    email: Optional[str] = None
    color: Optional[str] = None
    active: Optional[bool] = None


class CrewMemberIn(Body):
    user_id: str
    role: str = "member"                # crew_lead | member
    display_name: Optional[str] = None  # creates the user (role User) when they don't exist yet
    email: Optional[str] = None


class CrewSwcisIn(Body):
    application_ids: list[int]
    mode: str = "add"                   # add | remove


class AccessIn(Body):
    user_id: str
    role: str                            # stream: stream_lead | risk_lead | risk_team | member; SWCI: lead | delegate
    display_name: Optional[str] = None   # adds the person when they are new to Lego
    email: Optional[str] = None


class AccessPerson(Body):
    user_id: str
    display_name: Optional[str] = None
    email: Optional[str] = None


class AccessBulkIn(Body):
    kind: str                            # stream | swci
    ids: list[int]
    people: list[AccessPerson]
    role: str


class InboxRead(Body):
    ids: Optional[list[int]] = None
    risk_id: Optional[int] = None


class Decision(Body):
    note: Optional[str] = None


class SchemaIn(Body):
    """Columns of an initiative or template: {key?, label, type, required, options[], help, active}."""
    columns: list[dict[str, Any]] = []
    key_column: Optional[Union[str, list[str]]] = Field(None, description="Column key, or several that together identify a row")
    template_name: Optional[str] = None
    version: Optional[int] = None


class TemplateIn(Body):
    name: Optional[str] = None
    description: Optional[str] = None
    columns: Optional[list[dict[str, Any]]] = None
    key_column: Optional[Union[str, list[str]]] = Field(None, description="Column key, or several that together identify a row")
    from_template: Optional[int] = Field(None, description="Clone this template")
    from_initiative: Optional[int] = Field(None, description="Save this initiative's schema as a template")
    version: Optional[int] = None


class ItemIn(Body):
    version: Optional[int] = None
    status: Optional[str] = None
    owner: Optional[str] = None
    due_date: Optional[date] = None
    application_id: Optional[int] = None
    stream_id: Optional[int] = None
    risk_key: Optional[str] = None
    attributes: Optional[dict[str, Any]] = None


class ItemsBulk(Body):
    ids: list[int]
    set: Optional[dict[str, Any]] = None
    delete: bool = False


class PasteIn(Body):
    text: str
    has_header: bool = True


class ItemsImport(Body):
    rows: list[list[str]]
    mapping: list[str] = Field(..., description="One target per column: attr.<key>, a built-in, or '' to ignore")
    existing: str = "update"
    stream_id: Optional[int] = None
    schema_version: int


class ResyncIn(Body):
    rows: list[list[str]]
    mapping: list[str] = Field(..., description="One target per column: attr.<key>, application, owner, due_date, source_status, or ''")
    key_columns: list[str] = Field([], description="Column keys that together identify a row; empty = the initiative's own")
    closed_values: Optional[list[str]] = Field(None, description="Source status values that mean closed; omitted = recognised words")
    missing: str = Field("keep", description="Rows in Lego the extract doesn't have: keep, or close")
    headers: list[str] = Field([], description="The extract's headers: learned names and the status column are found by them")
    auto: bool = Field(True, description="Map columns by the headers and what this initiative learned (off once you map them yourself)")
    status_words: Optional[dict[str, str]] = Field(None, description="What source status values mean: open, closed or ignore")
    extract_date: Optional[str] = Field(None, description="When the extract was taken: work Lego moved on since then is left alone")
    confirm_big: bool = Field(False, description="Apply even though a large share of rows would close, reopen or be missing")

    stream_id: Optional[int] = None
    schema_version: int


class ResyncSettingsIn(Body):
    status_column: Optional[str] = None
    words: dict[str, str] = {}
    aliases: dict[str, str] = {}
    owners: dict[str, str] = {}
    blank_clears: bool = False
    missing: str = "keep"


class ContactsIn(Body):
    application_ids: list[int]
    leads: Optional[list[str]] = None
    mode: str = "replace"
    default_lead: Optional[str] = None
    email_group_id: Optional[int] = None
    crew: Optional[str] = None
    crew_id: Optional[int] = None


class WorkEntry(Body):
    kind: str
    ref_id: int
    due_date: Optional[date] = None      # overrides the date for this item
    assignee: Optional[str] = None       # overrides the lead for this item


class PrioritiseIn(Body):
    entries: list[WorkEntry]
    due_date: date
    assignee: Optional[str] = Field(None, description="A SWCI lead of the application; the default lead if omitted")
    email: Optional[bool] = Field(None, description="Email them or not; as set in Administration if omitted")
    note: Optional[str] = None


class WorkChange(Body):
    version: int
    assignee: Optional[str] = None
    due_date: Optional[date] = None
    note: Optional[str] = None


class WorkReport(Body):
    version: int
    status: str
    comment: Optional[str] = None


class WorkSignOff(Body):
    version: int
    accept: bool
    comment: Optional[str] = None


class WorkAck(Body):
    """SWCI lead: accept a new assignment, or send it back with a reason."""
    version: int
    accept: bool
    comment: Optional[str] = None


class WorkRef(Body):
    id: int
    version: int


class WorkReportMany(Body):
    items: list[WorkRef]
    status: str                    # what a SWCI lead reports: in_progress | blocked | completed | affirmed | closed ...
    comment: Optional[str] = None


class WorkWithdrawMany(Body):
    items: list[WorkRef]
    comment: Optional[str] = None   # why, kept on each item and in the lead's notice


class WorkNotify(Body):
    app_ids: list[int] = []        # only these SWCIs; empty: all I run
    message: Optional[str] = None  # a line at the top of each email


class WorkChase(Body):
    items: list[int]               # work item ids (not started, in progress, blocked)
    note: Optional[str] = None


class WorkUndoVerify(Body):
    version: Optional[int] = None
    reason: str


class WorkUndoVerifyMany(Body):
    items: list[WorkRef]
    reason: str


class WorkSignOffMany(Body):
    items: list[WorkRef]
    accept: bool          # true: signed off; false: back to the SWCI lead (comment required)
    comment: Optional[str] = None


class WorkVerifyMany(Body):
    items: list[WorkRef]
    status: str  # closed (done) | open (back to the SWCI lead; note required)
    note: Optional[str] = None


class WorkExternal(Body):
    version: int
    status: str  # open | closed
    note: Optional[str] = None
    comment: Optional[str] = None  # alias of note


class WorkComplete(Body):
    version: int
    comment: Optional[str] = None


class WorkWithdraw(Body):
    version: int
    comment: Optional[str] = None


class WorkOrder(Body):
    ids: list[int]


class WorkEmail(Body):
    ids: Optional[list[int]] = None
    message: Optional[str] = None
    confirm_recipients: Optional[list[str]] = Field(None, description="The addresses shown in the preview; sending refuses if they changed")


class SwciIn(Body):
    version: Optional[int] = None
    swci: Optional[str] = None
    name: Optional[str] = None
    lead: Optional[str] = None
    delegates: Optional[list[str]] = None
    stream_id: Optional[int] = None
    crew: Optional[str] = None
    crew_id: Optional[int] = None
    email_group_id: Optional[int] = None


class SwciPaste(Body):
    text: str
    create_people: bool = False
    commit: bool = False


class ScoreNote(Body):
    period: str
    body: str


class WorkAlert(Body):
    application_ids: list[int]
    message: Optional[str] = None
    email: bool = False
    items: Optional[list[int]] = None          # only these prioritised items, not all open on the SWCIs
