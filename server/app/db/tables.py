"""Relational core + JSON attributes.

Tables are declared without a schema; the engine maps them into the configured
schema (default ``lego``) via ``schema_translate_map`` so the same metadata runs
on SQL Server and on SQLite (tests / demo).

JSON columns are NVARCHAR(MAX) text holding a JSON object. Custom field values
live in ``risk.attributes`` / ``application.attributes`` keyed by
``field_definition.field_key``; definitions describe them, so new fields never
need a schema change.

Optimistic concurrency: every mutable row carries an integer ``version`` that
updates must match (``WHERE id = :id AND version = :v``) and bump.
"""
from __future__ import annotations

from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    BigInteger,
    MetaData,
    String,
    Table,
    UnicodeText,
    UniqueConstraint,
    Unicode,
)

NAMING = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}
metadata = MetaData(naming_convention=NAMING)


def _audit_cols():
    return [
        Column("created_at", DateTime, nullable=False),
        Column("created_by", Unicode(128), nullable=False),
        Column("updated_at", DateTime, nullable=False),
        Column("updated_by", Unicode(128), nullable=False),
        Column("version", Integer, nullable=False, server_default="1"),
    ]


# ── Settings (Administration > Settings) ──────────────────────────────────
# Only what differs from the defaults in core/settings.py.

app_setting = Table(
    "app_setting", metadata,
    Column("key", String(60), primary_key=True),
    Column("value", UnicodeText, nullable=False),               # JSON
    Column("updated_at", DateTime, nullable=False),
    Column("updated_by", Unicode(128), nullable=False),
)

# ── Lookups (admin-managed) ────────────────────────────────────────────────

category = Table(
    "category", metadata,
    Column("code", String(40), primary_key=True),
    Column("label", Unicode(120), nullable=False),
    Column("description", Unicode(500)),
    Column("sort_order", Integer, nullable=False, server_default="0"),
    Column("active", Boolean, nullable=False, server_default="1"),
)

severity = Table(
    "severity", metadata,
    Column("code", String(40), primary_key=True),
    Column("label", Unicode(120), nullable=False),
    # Higher rank = more severe. Drives sort order and heatmaps.
    Column("rank", Integer, nullable=False),
    Column("color", String(20), nullable=False, server_default="#94a3b8"),
    # Target remediation window, used to suggest a due date on create.
    Column("sla_days", Integer),
    Column("active", Boolean, nullable=False, server_default="1"),
)

status = Table(
    "status", metadata,
    Column("code", String(40), primary_key=True),
    Column("label", Unicode(120), nullable=False),
    Column("description", Unicode(500)),
    # is_open: counts as open work (overdue / due-soon apply).
    Column("is_open", Boolean, nullable=False, server_default="1"),
    # is_closed: entering it stamps closed_at; leaving it clears it.
    Column("is_closed", Boolean, nullable=False, server_default="0"),
    Column("is_initial", Boolean, nullable=False, server_default="0"),
    Column("color", String(20), nullable=False, server_default="#94a3b8"),
    Column("sort_order", Integer, nullable=False, server_default="0"),
    Column("active", Boolean, nullable=False, server_default="1"),
)

status_transition = Table(
    "status_transition", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("from_status", String(40), ForeignKey("status.code"), nullable=False),
    Column("to_status", String(40), ForeignKey("status.code"), nullable=False),
    Column("label", Unicode(120)),
    # Extra permission needed on top of risk.transition (e.g. risk.accept).
    Column("permission", String(60)),
    Column("requires_reason", Boolean, nullable=False, server_default="0"),
    Column("requires_evidence", Boolean, nullable=False, server_default="0"),
    # Four-eyes: the step becomes a request someone else (with the step's
    # permission) must approve before it happens.
    Column("requires_approval", Boolean, nullable=False, server_default="0"),
    # The step needs an end date (e.g. risk accepted until) after which the
    # risk comes back for review.
    Column("requires_expiry", Boolean, nullable=False, server_default="0"),
    UniqueConstraint("from_status", "to_status"),
)

tag = Table(
    "tag", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("code", String(60), nullable=False, unique=True),
    Column("label", Unicode(120), nullable=False),
    Column("color", String(20), nullable=False, server_default="#a78bfa"),
    Column("description", Unicode(500)),
    Column("active", Boolean, nullable=False, server_default="1"),
)

field_definition = Table(
    "field_definition", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    # Which record type the field extends: risk | application
    Column("entity", String(20), nullable=False),
    Column("field_key", String(60), nullable=False),
    Column("label", Unicode(120), nullable=False),
    Column("help_text", Unicode(500)),
    # text | number | date | boolean | dropdown | multiselect | url | user
    Column("data_type", String(20), nullable=False),
    Column("required", Boolean, nullable=False, server_default="0"),
    Column("default_value", UnicodeText),      # JSON
    Column("validation", UnicodeText),         # JSON {min,max,max_length,regex}
    Column("options", UnicodeText),            # JSON [{value,label,color?}]
    Column("categories", UnicodeText),         # JSON [category codes] | null = all
    Column("sort_order", Integer, nullable=False, server_default="0"),
    Column("searchable", Boolean, nullable=False, server_default="0"),
    Column("filterable", Boolean, nullable=False, server_default="0"),
    Column("show_in_grid", Boolean, nullable=False, server_default="0"),
    Column("active", Boolean, nullable=False, server_default="1"),
    *_audit_cols(),
    UniqueConstraint("entity", "field_key"),
)

# ── Application registry ───────────────────────────────────────────────────

application = Table(
    "application", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("swci", String(60), nullable=False, unique=True),
    Column("name", Unicode(200), nullable=False),
    Column("description", Unicode(2000)),
    Column("owner", Unicode(128)),
    Column("engineering_team", Unicode(200)),
    Column("business_area", Unicode(200)),
    Column("region", Unicode(60)),
    Column("criticality", String(20)),
    Column("lifecycle", String(30), nullable=False, server_default="active"),
    Column("crew_id", Integer),                       # the crew it belongs to (crew.id), always one of its stream's
    Column("crew", Unicode(120)),                     # that crew's name, kept by services/crews.py only, for lists
    Column("email_group_id", Integer),                # who prioritised work is emailed to
    Column("stream_id", Integer),                     # owning stream (team.id); new risks inherit it
    Column("attributes", UnicodeText, nullable=False, server_default="{}"),
    *_audit_cols(),
)
Index("ix_application_owner", application.c.owner)
Index("ix_application_stream", application.c.stream_id)
Index("ix_application_crew", application.c.crew_id)

# Explicit grants for users who are not the recorded owner.
application_access = Table(
    "application_access", metadata,
    Column("application_id", Integer, ForeignKey("application.id"), primary_key=True),
    Column("user_id", Unicode(128), primary_key=True),
    Column("access", String(20), nullable=False, server_default="read"),  # read | write
)

# ── Risk repository ────────────────────────────────────────────────────────

risk = Table(
    "risk", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("risk_key", String(20), unique=True),
    Column("title", Unicode(300), nullable=False),
    Column("description", UnicodeText),
    Column("category_code", String(40), ForeignKey("category.code"), nullable=False),
    Column("severity_code", String(40), ForeignKey("severity.code"), nullable=False),
    Column("status_code", String(40), ForeignKey("status.code"), nullable=False),
    Column("risk_owner", Unicode(128)),
    Column("remediation_owner", Unicode(128)),
    Column("remediation_plan", UnicodeText),
    Column("due_date", Date),
    Column("source_ref", Unicode(300)),
    Column("closed_at", DateTime),
    Column("attributes", UnicodeText, nullable=False, server_default="{}"),
    # Pre-lowered keyword index (see services/search_index.py). Binary collation
    # on SQL Server makes LIKE '%x%' ~15x faster; SQLite ignores collation.
    Column("search_text", Unicode(1000, collation="Latin1_General_BIN2").with_variant(Unicode(1000), "sqlite")),
    # The team queue working on this risk (see `team`); remediation_owner is the person.
    Column("assigned_team_id", Integer),
    # Likelihood x impact on a 1-5 scale; scores stored for sorting/filtering.
    Column("likelihood", Integer),
    Column("impact", Integer),
    Column("inherent_score", Integer),
    Column("residual_likelihood", Integer),
    Column("residual_impact", Integer),
    Column("residual_score", Integer),
    # When an accepted / deferred risk comes back for review.
    Column("accepted_until", Date),
    # Soft-delete: non-null means hidden from normal lists; admins restore or purge.
    Column("archived_at", DateTime),
    Column("archived_by", Unicode(128)),
    *_audit_cols(),
)
Index("ix_risk_assigned_team", risk.c.assigned_team_id)
Index("ix_risk_inherent_score", risk.c.inherent_score)
Index("ix_risk_accepted_until", risk.c.accepted_until)
Index("ix_risk_archived_at", risk.c.archived_at)
Index("ix_risk_status_due", risk.c.status_code, risk.c.due_date)
Index("ix_risk_severity", risk.c.severity_code)
Index("ix_risk_category", risk.c.category_code)
Index("ix_risk_risk_owner", risk.c.risk_owner)
Index("ix_risk_remediation_owner", risk.c.remediation_owner)
Index("ix_risk_created_by", risk.c.created_by)
Index("ix_risk_updated_at", risk.c.updated_at)

risk_application = Table(
    "risk_application", metadata,
    Column("risk_id", Integer, ForeignKey("risk.id"), primary_key=True),
    Column("application_id", Integer, ForeignKey("application.id"), primary_key=True),
    Column("is_primary", Boolean, nullable=False, server_default="0"),
)
Index("ix_risk_application_app", risk_application.c.application_id)

risk_tag = Table(
    "risk_tag", metadata,
    Column("risk_id", Integer, ForeignKey("risk.id"), primary_key=True),
    Column("tag_id", Integer, ForeignKey("tag.id"), primary_key=True),
)
Index("ix_risk_tag_tag", risk_tag.c.tag_id)

# Focused initiatives: priority workstreams with an optional target date / note.
# Separate from tags so free-form labels stay clean.
initiative = Table(
    "initiative", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("code", String(60), nullable=False, unique=True),
    Column("name", Unicode(160), nullable=False),
    Column("note", Unicode(1000)),
    Column("links", UnicodeText),  # JSON [{label, url}] — Confluence, SharePoint, boards, …
    Column("priority", Integer, nullable=False, server_default="2"),  # 1=critical … 4=low
    Column("target_date", Date),
    Column("color", String(20), nullable=False, server_default="#e60000"),
    Column("active", Boolean, nullable=False, server_default="1"),
    Column("status", String(20), nullable=False, server_default="active"),  # active | complete
    Column("sort_order", Integer, nullable=False, server_default="0"),
    Column("stream_id", Integer),  # whose it is; null = shared by all streams (services/streams.py)
    # Soft-delete: non-null means hidden from the board; leads/admins restore or purge.
    Column("archived_at", DateTime),
    Column("archived_by", Unicode(128)),
    *_audit_cols(),
)
Index("ix_initiative_priority", initiative.c.priority, initiative.c.sort_order)
Index("ix_initiative_archived_at", initiative.c.archived_at)
Index("ix_initiative_stream", initiative.c.stream_id)

# Risk team members assigned to drive an initiative (many-to-many).
initiative_owner = Table(
    "initiative_owner", metadata,
    Column("initiative_id", Integer, ForeignKey("initiative.id"), primary_key=True, autoincrement=False),
    Column("user_id", Unicode(128), primary_key=True, autoincrement=False),
)
Index("ix_initiative_owner_user", initiative_owner.c.user_id)

risk_initiative = Table(
    "risk_initiative", metadata,
    Column("risk_id", Integer, ForeignKey("risk.id"), primary_key=True),
    Column("initiative_id", Integer, ForeignKey("initiative.id"), primary_key=True),
)
Index("ix_risk_initiative_initiative", risk_initiative.c.initiative_id)

# Dynamic data under an initiative. A template is a saved set of columns; an
# initiative holds its OWN copy (initiative_schema), so editing a template
# never touches live data.
schema_template = Table(
    "schema_template", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("name", Unicode(160), nullable=False, unique=True),
    Column("description", Unicode(500)),
    Column("columns", UnicodeText, nullable=False),
    Column("key_column", String(400)),                # one column key, or several as "a,b"
    *_audit_cols(),
)

initiative_schema = Table(
    "initiative_schema", metadata,
    Column("initiative_id", Integer, primary_key=True, autoincrement=False),
    Column("columns", UnicodeText, nullable=False),
    Column("key_column", String(400)),                # unique per row ("a,b": together); re-pasting and resync match by it
    Column("template_name", Unicode(160)),            # where the copy came from (information only)
    # JSON: how this initiative's source extract reads (services/initiative_resync.py): status column, what each
    # status word means, header names, which side owns a column, blank cells, rows not in the extract.
    Column("resync", UnicodeText),
    *_audit_cols(),
)

# One tracked row. Its stream is its application's stream; stream_id is only
# the fallback for rows without an application (or one not in a stream).
initiative_item = Table(
    "initiative_item", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("initiative_id", Integer, nullable=False),
    Column("application_id", Integer),
    Column("stream_id", Integer),
    Column("risk_id", Integer),
    Column("status", String(20), nullable=False, server_default="todo"),  # todo | in_progress | blocked | done
    Column("owner", Unicode(128)),
    Column("due_date", Date),
    Column("key_value", Unicode(400)),
    Column("attributes", UnicodeText, nullable=False, server_default="{}"),
    # Risk team check in the external system after SWCI confirms (null until checked).
    Column("external_status", String(12)),  # open | closed
    Column("external_checked_at", DateTime),
    Column("external_checked_by", Unicode(128)),
    Column("external_note", Unicode(1000)),
    *_audit_cols(),
)
Index("ix_initiative_item_initiative", initiative_item.c.initiative_id, initiative_item.c.status)
Index("ix_initiative_item_owner", initiative_item.c.owner)
Index("ix_initiative_item_application", initiative_item.c.application_id)
Index("uq_initiative_item_key", initiative_item.c.initiative_id, initiative_item.c.key_value, unique=True,
      mssql_where=initiative_item.c.key_value.isnot(None), sqlite_where=initiative_item.c.key_value.isnot(None))

# People who do the work on an application (one or more per SWCI).
swci_lead = Table(
    "swci_lead", metadata,
    Column("application_id", Integer, primary_key=True, autoincrement=False),
    Column("user_id", Unicode(128), primary_key=True),          # stored lower-case
    Column("is_default", Boolean, nullable=False, server_default="0"),   # at most one per application
    Column("added_at", DateTime, nullable=False),
    Column("added_by", Unicode(128), nullable=False),
)
Index("ix_swci_lead_user", swci_lead.c.user_id)

# A risk or initiative row a risk lead prioritised for an application.
work_priority = Table(
    "work_priority", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("application_id", Integer, nullable=False),
    Column("kind", String(10), nullable=False),                 # risk | item
    Column("ref_id", Integer, nullable=False),
    Column("label", Unicode(200), nullable=False),              # snapshot, so history reads on after deletes
    Column("title", Unicode(300), nullable=False),
    Column("rank", Integer, nullable=False),
    Column("due_date", Date, nullable=False),
    Column("note", Unicode(1000)),
    Column("state", String(12), nullable=False),                # open | done | withdrawn
    Column("status", String(20), nullable=False),               # assigned | in_progress | blocked | completed | closed
    Column("assignee", Unicode(128)),                           # the SWCI lead it is for; None = all of them
    Column("assigned_by", Unicode(128), nullable=False),
    Column("assigned_at", DateTime, nullable=False),
    Column("status_by", Unicode(128)),
    Column("status_at", DateTime),
    Column("signed_by", Unicode(128)),
    Column("signed_at", DateTime),
    # What the SWCI lead reported (completed | affirmed | closed) while an initiative row waits in Verify, and kept once done.
    Column("reported_status", String(20)),
    # What the SWCI leads were last emailed about this item ("Notify SWCI leads"): the next email says only what changed.
    Column("notified_at", DateTime),
    Column("notified_due", Date),
    Column("notified_assignee", Unicode(128)),
    Column("notified_note", Unicode(1000)),
    Column("original_due", Date),                               # first date agreed
    Column("agreed_due", Date),                                 # date the score uses: moves only while it hasn't passed
    Column("version", Integer, nullable=False, server_default="1"),
)
Index("ix_work_priority_app", work_priority.c.application_id, work_priority.c.state)
Index("ix_work_priority_due", work_priority.c.state, work_priority.c.due_date)
Index("uq_work_priority_open", work_priority.c.application_id, work_priority.c.kind, work_priority.c.ref_id, unique=True,
      mssql_where=work_priority.c.state == "open", sqlite_where=work_priority.c.state == "open")

work_update = Table(
    "work_update", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("priority_id", Integer, nullable=False),
    Column("at", DateTime, nullable=False),
    Column("actor", Unicode(128), nullable=False),
    Column("action", String(20), nullable=False),
    Column("status", String(20)),
    Column("comment", Unicode(2000)),
)
Index("ix_work_update_priority", work_update.c.priority_id)
Index("ix_work_update_at", work_update.c.at)

# A period's score, fixed some days after it ended (services/scores.py).
swci_score = Table(
    "swci_score", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("application_id", Integer, nullable=False),
    Column("period", String(7), nullable=False),                # 2026-Q4 | 2026-H2 | 2026
    Column("score", Integer),                                   # null: not enough history
    Column("items", Integer, nullable=False),
    Column("lead", Unicode(128)),                               # who led it then
    Column("detail", UnicodeText, nullable=False),              # JSON {agg, rows}: how it came about
    Column("rules", Integer, nullable=False),
    Column("frozen_at", DateTime, nullable=False),
    UniqueConstraint("application_id", "period", name="uq_swci_score"),
)
Index("ix_swci_score_period", swci_score.c.period)

swci_score_note = Table(
    "swci_score_note", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("application_id", Integer, nullable=False),
    Column("period", String(7), nullable=False),
    Column("at", DateTime, nullable=False),
    Column("actor", Unicode(128), nullable=False),
    Column("body", Unicode(2000), nullable=False),
)
Index("ix_swci_score_note", swci_score_note.c.application_id, swci_score_note.c.period)

work_reminder = Table(
    "work_reminder", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("priority_id", Integer, nullable=False),
    Column("reason", String(60), nullable=False),               # due:<date>:<days> | late:<date>:<n>
    Column("recipient", Unicode(256), nullable=False),
    Column("status", String(12), nullable=False),               # sending | sent | failed
    Column("attempts", Integer, nullable=False, server_default="1"),
    Column("at", DateTime, nullable=False),
    Column("detail", Unicode(500)),
    UniqueConstraint("priority_id", "reason", "recipient", name="uq_work_reminder_claim"),
)

risk_comment = Table(
    "risk_comment", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("risk_id", Integer, ForeignKey("risk.id"), nullable=False),
    Column("body", UnicodeText, nullable=False),
    Column("kind", String(20), nullable=False, server_default="comment"),  # comment | evidence
    Column("created_at", DateTime, nullable=False),
    Column("created_by", Unicode(128), nullable=False),
)
Index("ix_risk_comment_risk", risk_comment.c.risk_id)

# Labeled links + uploaded files attached to a risk (control evidence).
risk_evidence = Table(
    "risk_evidence", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("risk_id", Integer, ForeignKey("risk.id"), nullable=False),
    Column("kind", String(20), nullable=False),  # link | file
    Column("label", Unicode(200), nullable=False),
    Column("url", Unicode(2000)),                 # http(s) for links
    Column("file_name", Unicode(260)),
    Column("content_type", String(120)),
    Column("size_bytes", Integer),
    Column("storage_key", Unicode(500)),          # relative path under evidence dir
    Column("created_at", DateTime, nullable=False),
    Column("created_by", Unicode(128), nullable=False),
)
Index("ix_risk_evidence_risk", risk_evidence.c.risk_id)

# What was uploaded. Apart from risk_evidence, so lists never read it.
risk_evidence_file = Table(
    "risk_evidence_file", metadata,
    Column("evidence_id", Integer, ForeignKey("risk_evidence.id"), primary_key=True, autoincrement=False),
    Column("content", LargeBinary, nullable=False),
)

# ── Audit (append-only) ────────────────────────────────────────────────────

audit_event = Table(
    "audit_event", metadata,
    Column("id", BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True),
    Column("occurred_at", DateTime, nullable=False),
    Column("actor", Unicode(128), nullable=False),
    Column("entity_type", String(40), nullable=False),
    Column("entity_id", String(60), nullable=False),
    # created | updated | status_changed | owner_changed | due_date_changed |
    # deleted | commented | ...
    Column("action", String(40), nullable=False),
    Column("changes", UnicodeText),   # JSON [{field, old, new}]
    Column("reason", Unicode(1000)),
    Column("correlation_id", String(64)),
    Column("client_ip", String(64)),
    Column("user_agent", Unicode(300)),
    Column("acted_by", Unicode(128)),   # an Admin who made this change as ``actor`` (View as with "Make changes" on)
)
Index("ix_audit_event_entity", audit_event.c.entity_type, audit_event.c.entity_id, audit_event.c.occurred_at)
Index("ix_audit_event_occurred_at", audit_event.c.occurred_at)
Index("ix_audit_event_actor", audit_event.c.actor, audit_event.c.occurred_at)

# ── Saved views (Explorer filters/columns) ────────────────────────────────

saved_view = Table(
    "saved_view", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("owner", Unicode(128), nullable=False),
    Column("surface", String(40), nullable=False, server_default="risks"),
    Column("name", Unicode(120), nullable=False),
    Column("definition", UnicodeText, nullable=False),  # JSON {filters, columns, sort}
    Column("shared", Boolean, nullable=False, server_default="0"),
    Column("created_at", DateTime, nullable=False),
    UniqueConstraint("owner", "surface", "name"),
)

# ── Daily snapshot for trend analysis ─────────────────────────────────────
# One row per (day, risk) capturing state; written by the snapshot job.

risk_snapshot = Table(
    "risk_snapshot", metadata,
    Column("snapshot_date", Date, primary_key=True),
    Column("risk_id", Integer, primary_key=True),
    Column("status_code", String(40), nullable=False),
    Column("severity_code", String(40), nullable=False),
    Column("category_code", String(40), nullable=False),
    Column("is_open", Boolean, nullable=False),
    Column("is_overdue", Boolean, nullable=False),
    Column("due_date", Date),
)
Index("ix_risk_snapshot_date", risk_snapshot.c.snapshot_date)

# ── Bulk import history ───────────────────────────────────────────────────

import_batch = Table(
    "import_batch", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("filename", Unicode(260), nullable=False),
    Column("created_at", DateTime, nullable=False),
    Column("created_by", Unicode(128), nullable=False),
    Column("duplicate_mode", String(20), nullable=False),   # skip | update
    Column("total_rows", Integer, nullable=False),
    Column("created_count", Integer, nullable=False),
    Column("updated_count", Integer, nullable=False),
    Column("skipped_count", Integer, nullable=False),
    Column("failed_count", Integer, nullable=False),
    Column("mapping", UnicodeText),    # JSON {source header: target}
    Column("errors", UnicodeText),     # JSON [{row, field, message}] (capped)
)
Index("ix_import_batch_created_at", import_batch.c.created_at)

# ── Admin-managed value lists (dropdown values for application fields, etc.)

value_list = Table(
    "value_list", metadata,
    Column("list_key", String(60), primary_key=True),
    Column("label", Unicode(120), nullable=False),
    Column("description", Unicode(500)),
    # strict: values must come from the list. Non-strict lists are suggestions
    # (free text still accepted), e.g. engineering team.
    Column("strict", Boolean, nullable=False, server_default="0"),
    # system lists are referenced by code and cannot be deleted.
    Column("system", Boolean, nullable=False, server_default="0"),
)

value_list_item = Table(
    "value_list_item", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("list_key", String(60), ForeignKey("value_list.list_key"), nullable=False),
    Column("value", Unicode(120), nullable=False),
    Column("label", Unicode(120), nullable=False),
    Column("color", String(20)),
    Column("sort_order", Integer, nullable=False, server_default="0"),
    Column("active", Boolean, nullable=False, server_default="1"),
    UniqueConstraint("list_key", "value"),
)
Index("ix_value_list_item_list", value_list_item.c.list_key, value_list_item.c.sort_order)

# ── Users & access ────────────────────────────────────────────────────────
# Identity comes from SSO / the gateway (user_id); what a user may do comes
# from here. Two roles: admin (all permissions, always) and user (the set in
# role_permission, editable by admins).

app_user = Table(
    "app_user", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", Unicode(128), nullable=False, unique=True),   # login, stored lower-case
    Column("display_name", Unicode(200), nullable=False),
    Column("email", Unicode(256)),
    Column("role", String(20), nullable=False),                     # admin | user
    Column("extra_roles", String(60)),                              # more levels on top: "admin,risk_member" (security/roles.py)
    Column("active", Boolean, nullable=False, server_default="1"),
    Column("last_seen_at", DateTime),
    *_audit_cols(),
    # Password sign-in (Administration > Settings): the short Windows-style login, and a salted one-way hash.
    Column("login_name", String(20)),                               # lower-case; unique when set
    Column("password_hash", String(255)),                           # None: set on next sign-in
    Column("password_set_at", DateTime),
    Column("failed_logins", Integer, nullable=False, server_default="0"),
    Column("locked_until", DateTime),
)
Index("ux_app_user_login", app_user.c.login_name, unique=True, mssql_where=app_user.c.login_name.isnot(None),
      sqlite_where=app_user.c.login_name.isnot(None))

# Signed-in browsers. Only a hash of the cookie is kept: a copy of this table signs nobody in.
user_session = Table(
    "user_session", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("token_hash", String(64), nullable=False, unique=True),
    Column("user_id", Unicode(128), nullable=False),                # lower-case
    Column("created_at", DateTime, nullable=False),
    Column("expires_at", DateTime, nullable=False),
    Column("last_seen_at", DateTime, nullable=False),
    Column("ip", String(64)),
    Column("user_agent", Unicode(300)),
)
Index("ix_user_session_user", user_session.c.user_id)

role_permission = Table(
    "role_permission", metadata,
    Column("role", String(20), primary_key=True),
    Column("permission", String(60), primary_key=True),
)

# ── Email groups (distribution lists for notify + future reports) ─────────

email_group = Table(
    "email_group", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("group_key", String(80), nullable=False, unique=True),
    Column("name", Unicode(160), nullable=False),
    Column("description", Unicode(500)),
    Column("active", Boolean, nullable=False, server_default="1"),
    *_audit_cols(),
)

email_group_member = Table(
    "email_group_member", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("group_id", Integer, ForeignKey("email_group.id"), nullable=False),
    # user = registered app_user (resolved to email at send time); email = literal address
    Column("kind", String(20), nullable=False),
    Column("user_id", Unicode(128)),
    Column("email", Unicode(256)),
    Column("created_at", DateTime, nullable=False),
    Column("created_by", Unicode(128), nullable=False),
)
Index("ix_email_group_member_group", email_group_member.c.group_id)
Index("ix_email_group_member_user", email_group_member.c.group_id, email_group_member.c.user_id)
Index("ix_email_group_member_email", email_group_member.c.group_id, email_group_member.c.email)

# ── Reminders / escalations (admin-managed in DB) ─────────────────────────
# Channel settings are a singleton row (id=1). Rules and delivery log are
# rows. Bootstrap YAML must not hold day-to-day notify config.

notification_setting = Table(
    "notification_setting", metadata,
    Column("id", Integer, primary_key=True),  # always 1
    Column("enabled", Boolean, nullable=False, server_default="0"),
    Column("base_url", Unicode(300), nullable=False, server_default="http://localhost:5180"),
    Column("email_enabled", Boolean, nullable=False, server_default="0"),
    # Local Linux MTA (sendmail -t). SMTP columns below are unused leftovers.
    Column("sendmail_path", Unicode(300), nullable=False, server_default="/usr/sbin/sendmail"),
    Column("from_address", Unicode(200)),
    Column("smtp_host", Unicode(200)),
    Column("smtp_port", Integer, nullable=False, server_default="587"),
    Column("smtp_user", Unicode(200)),
    Column("smtp_password", Unicode(500)),
    Column("smtp_use_tls", Boolean, nullable=False, server_default="1"),
    Column("teams_enabled", Boolean, nullable=False, server_default="0"),
    Column("teams_webhook_url", Unicode(1000)),
    # Automatic emails (services/mail_queue.py, Administration > Email)
    Column("mail_initiative", Boolean, nullable=False, server_default="1"),
    Column("mail_work", Boolean, nullable=False, server_default="1"),
    Column("mail_reminders", Boolean, nullable=False, server_default="1"),
    Column("remind_before", Integer, nullable=False, server_default="5"),       # days before the date
    Column("remind_every", Integer, nullable=False, server_default="1"),        # then every N days
    Column("remind_late_every", Integer, nullable=False, server_default="1"),   # and every N once overdue; 0 = not
    *_audit_cols(),
)

# Every email: waiting, sent or failed. refs = what it is about; the text is written when it is sent.
mail_queue = Table(
    "mail_queue", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("kind", String(20), nullable=False),                 # initiative | work | moved | reminder | manual | test
    Column("recipient", Unicode(256), nullable=False),
    Column("refs", UnicodeText, nullable=False),
    Column("subject", Unicode(300)),
    Column("status", String(12), nullable=False),               # queued | sending | sent | failed | cancelled
    Column("attempts", Integer, nullable=False, server_default="0"),
    Column("actor", Unicode(128), nullable=False),
    Column("created_at", DateTime, nullable=False),
    Column("at", DateTime, nullable=False),
    Column("detail", Unicode(500)),
    Column("body", UnicodeText),                                # exactly what was sent (HTML, or text)
)
Index("ix_mail_queue_status", mail_queue.c.status, mail_queue.c.at)
Index("ix_mail_queue_at", mail_queue.c.at)

notification_rule = Table(
    "notification_rule", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("rule_key", String(80), nullable=False, unique=True),
    Column("name", Unicode(160), nullable=False),
    # due_within | overdue
    Column("kind", String(40), nullable=False),
    Column("days", Integer),                 # due_within window
    Column("min_days_overdue", Integer),     # overdue threshold (optional)
    Column("channels", UnicodeText, nullable=False, server_default='["email"]'),       # JSON list
    Column("recipients", UnicodeText, nullable=False, server_default='["remediation_owner","risk_owner"]'),
    Column("also_notify", UnicodeText, nullable=False, server_default="[]"),           # JSON emails/user_ids
    Column("email_groups", UnicodeText, nullable=False, server_default="[]"),          # JSON group_key list
    Column("severities", UnicodeText, nullable=False, server_default="[]"),            # JSON codes; empty = all
    Column("categories", UnicodeText, nullable=False, server_default="[]"),
    Column("cooldown_days", Integer, nullable=False, server_default="1"),
    Column("sort_order", Integer, nullable=False, server_default="0"),
    Column("active", Boolean, nullable=False, server_default="1"),
    *_audit_cols(),
)

# ── Reports (templates + schedules) ───────────────────────────────────────
# Templates are filter recipes (+ email subject/intro). Schedules point at a
# template and one or more email groups. Preview/send reuse risk_query scope.

report_template = Table(
    "report_template", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("template_key", String(80), nullable=False, unique=True),
    Column("name", Unicode(160), nullable=False),
    Column("description", Unicode(500)),
    Column("definition", UnicodeText, nullable=False),  # JSON {filters, sort, columns, subject, intro}
    Column("sort_order", Integer, nullable=False, server_default="0"),
    Column("active", Boolean, nullable=False, server_default="1"),
    Column("system", Boolean, nullable=False, server_default="0"),
    *_audit_cols(),
)

report_schedule = Table(
    "report_schedule", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("template_id", Integer, ForeignKey("report_template.id"), nullable=False),
    Column("name", Unicode(160), nullable=False),
    # daily | weekly | monthly
    Column("cadence", String(20), nullable=False, server_default="daily"),
    # weekly: 0=Mon .. 6=Sun; monthly: day of month 1–31; null for daily
    Column("weekday", Integer),
    Column("hour_local", Integer, nullable=False, server_default="8"),
    Column("email_groups", UnicodeText, nullable=False, server_default="[]"),  # JSON group_key list
    Column("crews", UnicodeText, nullable=False, server_default="[]"),          # JSON crew names to limit to ("-" = no crew); [] = all
    # JSON audiences: crew_leads | risk_leads | stream_leads | risk_team | swci_leads, each person only their own rows
    Column("audiences", UnicodeText, nullable=False, server_default="[]"),
    Column("streams", UnicodeText, nullable=False, server_default="[]"),        # JSON stream ids to limit to; [] = all
    # Several times: days = weekdays 0=Mon..6 (weekly) or days of the month (monthly), hours = 0-23; weekday/hour_local hold the first.
    Column("days", UnicodeText, nullable=False, server_default="[]"),
    Column("hours", UnicodeText, nullable=False, server_default="[]"),
    Column("skip_empty", Boolean, nullable=False, server_default="1"),        # nothing to report: send nothing
    Column("enabled", Boolean, nullable=False, server_default="1"),
    Column("last_run_at", DateTime),
    Column("last_status", String(40)),
    *_audit_cols(),
)
Index("ix_report_schedule_template", report_schedule.c.template_id)

report_run = Table(
    "report_run", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("template_id", Integer, ForeignKey("report_template.id"), nullable=False),
    Column("schedule_id", Integer, ForeignKey("report_schedule.id")),
    Column("triggered_by", Unicode(128), nullable=False),  # user_id or system:reports
    Column("kind", String(20), nullable=False),  # preview | send | schedule
    Column("recipient_count", Integer, nullable=False, server_default="0"),
    Column("row_count", Integer, nullable=False, server_default="0"),
    Column("status", String(20), nullable=False),  # sent | dry_run | failed
    Column("detail", Unicode(1000)),
    Column("ran_at", DateTime, nullable=False),
    Column("correlation_id", String(64)),
)
Index("ix_report_run_ran_at", report_run.c.ran_at)

# One row per (rule_key, risk, recipient, channel) send — drives cooldowns.
notification_delivery = Table(
    "notification_delivery", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("rule_key", String(80), nullable=False),
    Column("risk_id", Integer, ForeignKey("risk.id"), nullable=False),
    Column("recipient", Unicode(256), nullable=False),  # email, user_id, or "teams"
    Column("channel", String(20), nullable=False),      # email | teams
    Column("sent_at", DateTime, nullable=False),
    Column("status", String(20), nullable=False),       # sent | dry_run | failed | skipped
    Column("detail", Unicode(1000)),
    Column("correlation_id", String(64)),
)
Index("ix_notification_delivery_lookup",
      notification_delivery.c.rule_key, notification_delivery.c.risk_id,
      notification_delivery.c.recipient, notification_delivery.c.channel,
      notification_delivery.c.sent_at)
Index("ix_notification_delivery_sent_at", notification_delivery.c.sent_at)

# ── Teams (work queues) ───────────────────────────────────────────────────
# A risk can be assigned to a team (the queue doing the work) as well as to a
# person (remediation_owner). Members of a team see and can pick up its risks.

team = Table(
    "team", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("code", String(60), nullable=False, unique=True),
    Column("name", Unicode(160), nullable=False),
    Column("description", Unicode(500)),
    Column("email", Unicode(256)),                 # shared mailbox, for notifications
    Column("color", String(20)),
    Column("active", Boolean, nullable=False, server_default="1"),
    *_audit_cols(),
)

team_member = Table(
    "team_member", metadata,
    Column("team_id", Integer, ForeignKey("team.id"), primary_key=True),
    Column("user_id", Unicode(128), primary_key=True),
    Column("role", String(20), nullable=False, server_default="member"),   # member | risk_lead | stream_lead
    # Stream admin: a stream lead who also runs Users & access for this stream's people (services/user_service.py).
    Column("stream_admin", Boolean, nullable=False, server_default="0"),
    Column("added_at", DateTime, nullable=False),
    Column("added_by", Unicode(128), nullable=False),
)
Index("ix_team_member_user", team_member.c.user_id)

# Crews: groups of SWCIs inside one stream. Their people follow how those SWCIs' work is going (read-only).
crew = Table(
    "crew", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("stream_id", Integer, ForeignKey("team.id"), nullable=False),
    Column("name", Unicode(120), nullable=False),
    Column("description", Unicode(500)),
    Column("email", Unicode(256)),                 # shared mailbox
    Column("color", String(20)),
    Column("active", Boolean, nullable=False, server_default="1"),
    *_audit_cols(),
    UniqueConstraint("stream_id", "name", name="uq_crew_stream_name"),
)

crew_member = Table(
    "crew_member", metadata,
    Column("crew_id", Integer, ForeignKey("crew.id"), primary_key=True),
    Column("user_id", Unicode(128), primary_key=True),                     # stored lower-case
    Column("role", String(20), nullable=False, server_default="member"),   # crew_lead | member
    Column("added_at", DateTime, nullable=False),
    Column("added_by", Unicode(128), nullable=False),
)
Index("ix_crew_member_user", crew_member.c.user_id)


# ── Approvals (four-eyes on lifecycle steps, e.g. risk acceptance) ─────────

risk_approval = Table(
    "risk_approval", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("risk_id", Integer, nullable=False),
    Column("from_status", String(40), nullable=False),
    Column("to_status", String(40), nullable=False),
    Column("status", String(20), nullable=False, server_default="pending"),  # pending|approved|rejected|cancelled
    Column("requested_by", Unicode(128), nullable=False),
    Column("requested_at", DateTime, nullable=False),
    Column("approver", Unicode(128), nullable=False),
    Column("reason", Unicode(1000)),
    Column("evidence", UnicodeText),
    Column("expires_on", Date),
    Column("decided_by", Unicode(128)),
    Column("decided_at", DateTime),
    Column("decision_note", Unicode(1000)),
)
Index("ix_risk_approval_pending", risk_approval.c.status, risk_approval.c.approver)
Index("ix_risk_approval_risk", risk_approval.c.risk_id)

# ── Follows + in-app inbox ────────────────────────────────────────────────

risk_follow = Table(
    "risk_follow", metadata,
    Column("risk_id", Integer, primary_key=True),
    Column("user_id", Unicode(128), primary_key=True),
    Column("created_at", DateTime, nullable=False),
)
Index("ix_risk_follow_user", risk_follow.c.user_id)

inbox_item = Table(
    "inbox_item", metadata,
    Column("id", BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True),
    Column("user_id", Unicode(128), nullable=False),
    Column("kind", String(30), nullable=False),     # change|assigned|team|mention|approval_request|approval_decision|expiry
    Column("risk_id", Integer),
    Column("title", Unicode(300), nullable=False),
    Column("body", Unicode(1000)),
    Column("actor", Unicode(128)),
    Column("created_at", DateTime, nullable=False),
    Column("read_at", DateTime),
)
Index("ix_inbox_item_user", inbox_item.c.user_id, inbox_item.c.read_at, inbox_item.c.created_at)

# ── Usage (Administration > Usage): where people go in Lego and for how long ──
# One row per screen opened, per active minute ("beat": the tab was visible and in use), per feature used
# (a dialog, a right-click action, a grid copy or export) and per password sign-in. Kept USAGE_DAYS (services/usage.py).
usage_event = Table(
    "usage_event", metadata,
    Column("id", BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True),
    Column("at", DateTime, nullable=False),
    Column("user_id", Unicode(128), nullable=False),     # lower-case
    Column("visit", String(40)),                          # one browser tab's stay, from the client
    Column("kind", String(12), nullable=False),           # view | beat | feature | signin
    Column("screen", Unicode(120)),                       # the route, e.g. /initiatives/[id]?tab=progress
    Column("name", Unicode(160)),                         # the feature, e.g. "Menu · Pull back…"
)
Index("ix_usage_event_at", usage_event.c.at)
Index("ix_usage_event_user", usage_event.c.user_id, usage_event.c.at)
