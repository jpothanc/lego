"""Baseline configuration + realistic sample data.

``seed_config`` installs the default lifecycle, severities, categories, tags and
custom fields (safe to run on an empty database). ``seed_samples`` adds
applications and risks spread over the last ~14 months so dashboards and trends
have something to show. Both refuse to run over existing data unless reset.
"""
from __future__ import annotations

import json
import random
from datetime import datetime, timedelta

from sqlalchemy import delete, func, insert, select, update

from app.core.context import today, utcnow
from app.db.engine import Database
from app.db.value_lists import backfill_used_values, install_system_lists
from app.db.users_seed import install_access
from app.db.tables import app_user, role_permission
from app.db.tables import (
    import_batch, value_list, value_list_item,
    application, application_access, audit_event, category, field_definition, initiative, risk, risk_application,
    risk_comment, risk_evidence, risk_initiative, risk_snapshot, risk_tag, saved_view, severity, status,
    status_transition, tag,
    notification_delivery, notification_rule, notification_setting, email_group, email_group_member,
    report_run, report_schedule, report_template,
)
from app.db.notify_seed import install_notifications
from app.db.report_seed import install_report_templates

SEED_USER = "system.seed"

CATEGORIES = [
    ("CYBER", "Cybersecurity", "Vulnerabilities, access control, exposure"),
    ("REG", "Regulatory", "Regulatory obligations and findings"),
    ("AUDIT", "Audit finding", "Internal or external audit issues"),
    ("TECHDEBT", "Technology debt", "Architecture and code health"),
    ("OPS", "Operational", "Resilience, capacity, process"),
    ("EOL", "End of life", "Unsupported software and infrastructure"),
    ("DATA", "Data management", "Data quality, retention, lineage"),
]
SEVERITIES = [
    ("CRITICAL", "Critical", 4, "#f43f5e", 30),
    ("HIGH", "High", 3, "#fb923c", 60),
    ("MEDIUM", "Medium", 2, "#fbbf24", 120),
    ("LOW", "Low", 1, "#34d399", 180),
]
# code, label, is_open, is_closed, is_initial, color, sort
STATUSES = [
    ("OPEN", "Open", True, False, True, "#60a5fa", 10),
    ("IN_PROGRESS", "In progress", True, False, False, "#a78bfa", 20),
    ("BLOCKED", "Blocked", True, False, False, "#f87171", 30),
    ("PENDING_VALIDATION", "Pending validation", True, False, False, "#22d3ee", 40),
    ("DEFERRED", "Deferred", False, False, False, "#94a3b8", 50),
    ("RISK_ACCEPTED", "Risk accepted", False, True, False, "#fbbf24", 60),
    ("CLOSED", "Closed", False, True, False, "#34d399", 70),
]
# from, to, label, permission, reason, evidence
TRANSITIONS = [
    ("OPEN", "IN_PROGRESS", "Start remediation", None, False, False),
    ("OPEN", "BLOCKED", "Mark blocked", None, True, False),
    ("OPEN", "DEFERRED", "Defer", "risk.accept", True, False),
    ("OPEN", "RISK_ACCEPTED", "Accept risk", "risk.accept", True, True),
    ("IN_PROGRESS", "BLOCKED", "Mark blocked", None, True, False),
    ("IN_PROGRESS", "PENDING_VALIDATION", "Submit for validation", None, False, True),
    ("IN_PROGRESS", "RISK_ACCEPTED", "Accept risk", "risk.accept", True, True),
    ("BLOCKED", "IN_PROGRESS", "Unblock", None, False, False),
    ("PENDING_VALIDATION", "CLOSED", "Validate & close", "risk.close", False, True),
    ("PENDING_VALIDATION", "IN_PROGRESS", "Reject validation", None, True, False),
    ("DEFERRED", "OPEN", "Resume", None, True, False),
    ("RISK_ACCEPTED", "OPEN", "Reopen", None, True, False),
    ("CLOSED", "OPEN", "Reopen", "risk.close", True, False),
]
TAGS = [
    ("cybersecurity", "Cybersecurity", "#f43f5e"), ("regulatory", "Regulatory", "#fbbf24"),
    ("audit", "Audit", "#fb923c"), ("tech-debt", "Technology Debt", "#a78bfa"),
    ("operational-risk", "Operational Risk", "#60a5fa"), ("infrastructure", "Infrastructure", "#22d3ee"),
    ("vulnerability", "Vulnerability", "#f87171"), ("end-of-life", "End of Life", "#94a3b8"),
    ("compliance", "Compliance", "#34d399"), ("mandatory", "Mandatory Remediation", "#e879f9"),
]
# code, name, note, priority, target months ahead, color, prefer category codes, max risks
INITIATIVES = [
    ("pci-dss-2027", "PCI DSS remediations",
     "Board target Jan 2027 — weekly status on open criticals and blocked items.",
     1, 14, "#e60000", ("CYBER", "REG", "AUDIT"), 28),
    ("zero-trust", "Zero Trust rollout",
     "Phase 1: privileged access + MFA on tier-1 SWCIs. Target Q2 next year.",
     1, 8, "#c41e3a", ("CYBER", "TECHDEBT"), 22),
    ("eol-cleanup", "End-of-life cleanup",
     "Retire unsupported platforms before renewal season.",
     2, 6, "#fb923c", ("EOL", "TECHDEBT", "OPS"), 18),
    ("audit-findings", "External audit findings",
     "Close out the last external audit pack; pending validation counts as almost done.",
     2, 4, "#a78bfa", ("AUDIT", "REG", "DATA"), 16),
]
FIELDS = [
    # entity, key, label, type, extra
    ("risk", "cve_id", "CVE", "text", {"searchable": True, "categories": ["CYBER", "EOL"],
                                       "validation": {"regex": r"CVE-\d{4}-\d{4,7}", "regex_message": "must look like CVE-2024-12345"},
                                       "help_text": "Common Vulnerabilities and Exposures identifier"}),
    ("risk", "cvss_score", "CVSS score", "number", {"categories": ["CYBER"], "validation": {"min": 0, "max": 10},
                                                     "show_in_grid": True}),
    ("risk", "regulation", "Regulation", "dropdown", {"categories": ["REG", "AUDIT"], "filterable": True, "show_in_grid": True,
                                                      "options": [{"value": "DORA", "label": "DORA"}, {"value": "SOX", "label": "SOX"},
                                                                  {"value": "GDPR", "label": "GDPR"}, {"value": "MAS-TRM", "label": "MAS TRM"},
                                                                  {"value": "PRA-SS1/21", "label": "PRA SS1/21"}]}),
    ("risk", "environments", "Environments", "multiselect", {"filterable": True,
                                                              "options": [{"value": "prod", "label": "Production"},
                                                                          {"value": "uat", "label": "UAT"},
                                                                          {"value": "dev", "label": "Development"},
                                                                          {"value": "dr", "label": "DR"}]}),
    ("risk", "customer_impact", "Customer impacting", "boolean", {"filterable": True, "default_value": False}),
    ("risk", "ticket_url", "Remediation ticket", "url", {"help_text": "Link to the Jira/ServiceNow item"}),
    ("risk", "control_owner", "Control owner", "user", {"searchable": True}),
    ("application", "hosting", "Hosting", "dropdown", {"filterable": True,
                                                       "options": [{"value": "on-prem", "label": "On-prem"},
                                                                   {"value": "azure", "label": "Azure"},
                                                                   {"value": "aws", "label": "AWS"},
                                                                   {"value": "saas", "label": "SaaS"}]}),
    ("application", "tech_stack", "Tech stack", "text", {"searchable": True}),
    ("application", "repo_url", "Repository", "url", {}),
]

APPS = [
    ("SWCI-1001", "Order Router", "Equities", "EMEA", "tier1", "Low-latency order routing to venues", "java/kdb"),
    ("SWCI-1002", "Smart Order Gateway", "Equities", "APAC", "tier1", "Client FIX gateway", "java"),
    ("SWCI-1003", "Market Data Hub", "Market Data", "Global", "tier1", "Normalised market data fan-out", "c++"),
    ("SWCI-1004", "Reference Data Admin", "Reference Data", "Global", "tier2", "Instrument master maintenance", "python/mssql"),
    ("SWCI-1005", "Post-Trade Matcher", "Operations", "EMEA", "tier1", "Trade confirmation & matching", "java/oracle"),
    ("SWCI-1006", "Settlement Engine", "Operations", "AMER", "tier1", "Settlement instruction generation", "cobol/db2"),
    ("SWCI-1007", "Risk Analytics", "Risk", "Global", "tier2", "Intraday exposure analytics", "python/spark"),
    ("SWCI-1008", "Client Portal", "Client Services", "EMEA", "tier2", "External client reporting", "react/node"),
    ("SWCI-1009", "Regulatory Reporting", "Compliance", "EMEA", "tier1", "MiFIR / EMIR transaction reporting", "java/mssql"),
    ("SWCI-1010", "Surveillance", "Compliance", "Global", "tier1", "Trade surveillance alerts", "python/kdb"),
    ("SWCI-1011", "Data Quality Checks", "Reference Data", "Global", "tier3", "DQ rules against MSSQL", "python/svelte"),
    ("SWCI-1012", "Log Analytics", "Technology", "APAC", "tier3", "Tomcat access-log analytics", "python/svelte"),
    ("SWCI-1013", "Identity Service", "Technology", "Global", "tier1", "Authentication and entitlements", "java"),
    ("SWCI-1014", "Pricing Service", "Fixed Income", "AMER", "tier2", "Bond pricing", "c#"),
    ("SWCI-1015", "Collateral Manager", "Operations", "AMER", "tier2", "Margin & collateral", "java/oracle"),
    ("SWCI-1016", "Batch Scheduler", "Technology", "Global", "tier2", "Enterprise job scheduling", "autosys"),
    ("SWCI-1017", "Data Warehouse", "Data", "Global", "tier2", "Analytical warehouse", "mssql/ssis"),
    ("SWCI-1018", "Notification Hub", "Technology", "EMEA", "tier3", "Email / chat notifications", "python"),
]
PEOPLE = ["a.khan", "b.lee", "c.martin", "d.okafor", "e.rossi", "f.chen", "g.patel", "h.schmidt", "i.nakamura", "j.silva"]
TEAMS = ["Trading Tech", "Ops Tech", "Data Platform", "Core Infra", "Client Tech", "Compliance Tech"]

RISK_TEMPLATES = [
    ("CYBER", "Log4j-class vulnerability in bundled library", ["cybersecurity", "vulnerability"], {"cve_id": "CVE-2021-44228", "cvss_score": 10}),
    ("CYBER", "TLS 1.0 still enabled on internal endpoint", ["cybersecurity", "infrastructure"], {"cvss_score": 6.5}),
    ("CYBER", "Service account with non-expiring password", ["cybersecurity", "compliance"], {"cvss_score": 7.2}),
    ("CYBER", "Outdated OpenSSL in container base image", ["vulnerability"], {"cve_id": "CVE-2023-0286", "cvss_score": 7.4}),
    ("CYBER", "Excessive production access for support group", ["cybersecurity", "audit"], {"cvss_score": 5.9}),
    ("REG", "Incomplete transaction reporting fields", ["regulatory", "mandatory"], {"regulation": "DORA"}),
    ("REG", "Record retention below regulatory minimum", ["regulatory", "compliance"], {"regulation": "MAS-TRM"}),
    ("REG", "Third-party exit plan not documented", ["regulatory"], {"regulation": "PRA-SS1/21"}),
    ("AUDIT", "Change approvals missing for emergency releases", ["audit", "compliance"], {"regulation": "SOX"}),
    ("AUDIT", "Quarterly access recertification overdue", ["audit"], {"regulation": "SOX"}),
    ("AUDIT", "Personal data in non-production copies", ["audit", "compliance"], {"regulation": "GDPR"}),
    ("TECHDEBT", "Hard-coded connection strings in config", ["tech-debt"], {}),
    ("TECHDEBT", "No automated regression suite for core flow", ["tech-debt"], {}),
    ("TECHDEBT", "Single maintainer for critical module", ["tech-debt", "operational-risk"], {}),
    ("OPS", "No tested DR failover in 12 months", ["operational-risk", "infrastructure"], {"customer_impact": True}),
    ("OPS", "Capacity headroom below 20% at peak", ["operational-risk"], {"customer_impact": True}),
    ("OPS", "Manual EOD step without runbook", ["operational-risk"], {}),
    ("EOL", "Windows Server 2012 R2 hosts out of support", ["end-of-life", "infrastructure"], {}),
    ("EOL", "Java 8 runtime past vendor support", ["end-of-life", "tech-debt"], {}),
    ("EOL", "SQL Server 2014 instance end of extended support", ["end-of-life", "infrastructure", "mandatory"], {}),
    ("DATA", "Golden-source conflicts for instrument identifiers", ["operational-risk"], {}),
    ("DATA", "No lineage for regulatory data feeds", ["regulatory"], {"regulation": "DORA"}),
]


def _invalidate():
    from app.services.meta_service import invalidate_lookups
    invalidate_lookups()


def is_empty(db: Database) -> bool:
    with db.read() as conn:
        return not conn.execute(select(func.count()).select_from(status)).scalar()


def reset(db: Database) -> None:
    """Dev-only wipe. On SQL Server the audit immutability trigger is paused
    for the duration and re-enabled before the transaction commits."""
    _invalidate()
    from sqlalchemy import text
    from app.db.tables import team, team_member
    trig = "[%s].[trg_audit_event_immutable]" % db.schema
    toggle = ("IF OBJECT_ID('%s') IS NOT NULL {0} TRIGGER %s ON [%s].[audit_event]" % (trig, trig, db.schema))
    with db.begin() as conn:
        if not db.is_sqlite:
            conn.execute(text(toggle.format("DISABLE")))
        from app.db.tables import inbox_item, risk_approval, risk_follow
        from app.db.tables import initiative_item, initiative_schema, schema_template
        from app.db.tables import app_setting, initiative_owner, risk_evidence_file
        for t in (app_setting, initiative_owner, risk_evidence_file):
            conn.execute(delete(t))
        from app.db.tables import mail_queue, swci_lead, swci_score, swci_score_note, work_priority, work_reminder, work_update
        for t in (mail_queue, swci_score_note, swci_score, work_reminder, work_update, work_priority, swci_lead, initiative_item, initiative_schema, schema_template, inbox_item, risk_follow, risk_approval, team_member, team, report_run, report_schedule, report_template,
                  notification_delivery, notification_rule, notification_setting,
                  email_group_member, email_group,
                  app_user, role_permission, import_batch, value_list_item, value_list,
                  risk_snapshot, risk_evidence, risk_comment, risk_initiative, risk_tag, risk_application,
                  audit_event, saved_view, risk, application_access, application, initiative,
                  field_definition, status_transition, tag, status, severity, category):
            conn.execute(delete(t))
        if not db.is_sqlite:
            conn.execute(text(toggle.format("ENABLE")))


def seed_config(db: Database) -> None:
    _invalidate()
    now = utcnow()
    with db.begin() as conn:
        conn.execute(insert(category), [{"code": c, "label": l, "description": d, "sort_order": i * 10, "active": True}
                                        for i, (c, l, d) in enumerate(CATEGORIES)])
        conn.execute(insert(severity), [{"code": c, "label": l, "rank": r, "color": col, "sla_days": sla, "active": True}
                                        for c, l, r, col, sla in SEVERITIES])
        conn.execute(insert(status), [{"code": c, "label": l, "is_open": o, "is_closed": cl, "is_initial": ini,
                                       "color": col, "sort_order": so, "active": True}
                                      for c, l, o, cl, ini, col, so in STATUSES])
        conn.execute(insert(status_transition), [{"from_status": f, "to_status": t, "label": l, "permission": p,
                                                  "requires_reason": r, "requires_evidence": e}
                                                 for f, t, l, p, r, e in TRANSITIONS])
        conn.execute(insert(tag), [{"code": c, "label": l, "color": col, "active": True} for c, l, col in TAGS])
        rows = []
        for i, (entity, key, label, dtype, extra) in enumerate(FIELDS):
            rows.append({
                "entity": entity, "field_key": key, "label": label, "data_type": dtype,
                "help_text": extra.get("help_text"), "required": False,
                "default_value": json.dumps(extra["default_value"]) if "default_value" in extra else None,
                "validation": json.dumps(extra.get("validation")) if extra.get("validation") else None,
                "options": json.dumps(extra.get("options")) if extra.get("options") else None,
                "categories": json.dumps(extra.get("categories")) if extra.get("categories") else None,
                "sort_order": i * 10, "searchable": extra.get("searchable", False),
                "filterable": extra.get("filterable", False), "show_in_grid": extra.get("show_in_grid", False),
                "active": True, "created_at": now, "created_by": SEED_USER, "updated_at": now,
                "updated_by": SEED_USER, "version": 1,
            })
        conn.execute(insert(field_definition), rows)
        install_system_lists(conn)
        install_access(conn)
        from app.db.top3_seed import flag_acceptance_steps
        flag_acceptance_steps(conn)
        install_notifications(conn, actor=SEED_USER)
        install_report_templates(conn, actor=SEED_USER)


def seed_samples(db: Database, n_risks: int = 160, rnd_seed: int = 7) -> None:
    _invalidate()
    rnd = random.Random(rnd_seed)
    now = utcnow()
    t0 = today()
    with db.begin() as conn:
        tag_ids = {r[0]: r[1] for r in conn.execute(select(tag.c.code, tag.c.id))}
        app_ids = []
        for i, (swci, name, area, region, crit, desc, stack) in enumerate(APPS):
            owner = PEOPLE[i % len(PEOPLE)]
            created = now - timedelta(days=500 - i * 3)
            attrs = {"hosting": rnd.choice(["on-prem", "on-prem", "azure", "aws", "saas"]), "tech_stack": stack}
            aid = conn.execute(insert(application).values(
                swci=swci, name=name, description=desc, owner=owner, engineering_team=TEAMS[i % len(TEAMS)],
                business_area=area, region=region, criticality=crit, lifecycle="active",
                attributes=json.dumps(attrs), created_at=created, created_by=SEED_USER,
                updated_at=created, updated_by=SEED_USER, version=1)).inserted_primary_key[0]
            app_ids.append((aid, owner))

        sev_weights = [("CRITICAL", 1), ("HIGH", 3), ("MEDIUM", 4), ("LOW", 2)]
        sla = {c: s for c, _, _, _, s in SEVERITIES}

        def pick_sev():
            pool = [c for c, w in sev_weights for _ in range(w)]
            return rnd.choice(pool)

        audit_rows = []
        for n in range(n_risks):
            cat, title, tags, attrs = RISK_TEMPLATES[n % len(RISK_TEMPLATES)]
            sev = pick_sev()
            age = int(rnd.triangular(1, 420, 90))
            created = datetime.combine(t0 - timedelta(days=age), datetime.min.time()) + timedelta(hours=rnd.randint(8, 18))
            due = created.date() + timedelta(days=sla[sev] + rnd.randint(-10, 40))
            # Older items are more likely to be closed.
            roll = rnd.random()
            if age > 60 and roll < 0.45:
                st = "CLOSED"
            elif age > 30 and roll < 0.52:
                st = "RISK_ACCEPTED"
            elif roll < 0.62:
                st = "PENDING_VALIDATION"
            elif roll < 0.70:
                st = "BLOCKED"
            elif roll < 0.74:
                st = "DEFERRED"
            elif roll < 0.88:
                st = "IN_PROGRESS"
            else:
                st = "OPEN"
            closed_at = None
            if st in ("CLOSED", "RISK_ACCEPTED"):
                closed_at = created + timedelta(days=rnd.randint(5, max(6, min(age - 1, 200))))
                if closed_at > now:
                    closed_at = now - timedelta(days=1)
            primary, owner = app_ids[(n * 7 + rnd.randint(0, 3)) % len(app_ids)]
            linked = [primary]
            if rnd.random() < 0.18:
                other = rnd.choice(app_ids)[0]
                if other != primary:
                    linked.append(other)
            remediation = None if rnd.random() < 0.08 and st == "OPEN" else rnd.choice(PEOPLE)
            a = dict(attrs)
            if cat in ("CYBER", "OPS") and "environments" not in a:
                a["environments"] = rnd.sample(["prod", "uat", "dev", "dr"], rnd.randint(1, 3))
            if rnd.random() < 0.4:
                a["ticket_url"] = "https://jira.example.internal/browse/RSK-%d" % (1000 + n)
            # Likelihood × impact, loosely tracking severity; residual after controls.
            base = {"CRITICAL": 4, "HIGH": 4, "MEDIUM": 3, "LOW": 2}[sev]
            lk_ = max(1, min(5, base + rnd.choice([-1, 0, 0, 1]))) if rnd.random() < 0.85 else None
            im_ = max(1, min(5, base + rnd.choice([-1, 0, 1]))) if lk_ else None
            rl_ = max(1, lk_ - rnd.choice([0, 1, 1, 2])) if lk_ and st != "OPEN" else None
            ri_ = max(1, im_ - rnd.choice([0, 0, 1])) if rl_ else None
            acc_until = None
            if st in ("RISK_ACCEPTED", "DEFERRED"):
                acc_until = t0 + timedelta(days=rnd.choice([12, 25, 45, 90, 180, 300]))
            app_name = APPS[[x[0] for x in app_ids].index(primary)][1]
            rid = conn.execute(insert(risk).values(
                title="%s — %s" % (title, app_name), description="Identified during %s review. %s" % (
                    rnd.choice(["quarterly", "annual", "ad-hoc", "pen-test", "audit"]), title + "."),
                category_code=cat, severity_code=sev, status_code=st, risk_owner=owner,
                remediation_owner=remediation,
                remediation_plan=rnd.choice([None, "Upgrade and redeploy.", "Patch in next release window.",
                                             "Decommission component.", "Implement compensating control."]),
                due_date=due, source_ref=rnd.choice(["Audit 2025-Q4", "Pen test 2026-03", "Email from CISO",
                                                     "Vendor advisory", "Self-identified", None]),
                closed_at=closed_at, attributes=json.dumps(a),
                likelihood=lk_, impact=im_, inherent_score=lk_ * im_ if lk_ else None,
                residual_likelihood=rl_, residual_impact=ri_, residual_score=rl_ * ri_ if rl_ else None,
                accepted_until=acc_until,
                created_at=created, created_by=owner, updated_at=closed_at or created,
                updated_by=owner, version=1)).inserted_primary_key[0]
            conn.execute(update(risk).where(risk.c.id == rid).values(risk_key="RSK-%05d" % rid))
            conn.execute(insert(risk_application), [{"risk_id": rid, "application_id": x, "is_primary": i == 0}
                                                    for i, x in enumerate(linked)])
            conn.execute(insert(risk_tag), [{"risk_id": rid, "tag_id": tag_ids[t]} for t in tags if t in tag_ids])
            audit_rows.append({"occurred_at": created, "actor": owner, "entity_type": "risk", "entity_id": str(rid),
                               "action": "created", "changes": json.dumps([{"field": "status_code", "old": None, "new": "OPEN"}]),
                               "reason": None, "correlation_id": None})
            if st != "OPEN":
                audit_rows.append({"occurred_at": closed_at or (created + timedelta(days=3)), "actor": remediation or owner,
                                   "entity_type": "risk", "entity_id": str(rid), "action": "status_changed",
                                   "changes": json.dumps([{"field": "status_code", "old": "OPEN", "new": st}]),
                                   "reason": "Seeded history", "correlation_id": None})
        conn.execute(insert(audit_event), audit_rows)
        backfill_used_values(conn)
        from app.services.meta_service import _load_lookups_db
        from app.services.search_index import reindex_all
        reindex_all(conn, _load_lookups_db(conn))
        from app.db.top3_seed import backfill_follows
        backfill_follows(conn)
        from app.db.tables import app_user as _u
        names = {"a.khan": "Aisha Khan", "b.lee": "Brian Lee", "c.martin": "Claire Martin", "d.okafor": "David Okafor",
                 "e.rossi": "Elena Rossi", "f.chen": "Feng Chen", "g.patel": "Gita Patel", "h.schmidt": "Hans Schmidt",
                 "i.nakamura": "Ichiro Nakamura", "j.silva": "Joana Silva",
                 "m.chen": "Mei Chen", "j.park": "Jin Park"}
        risk_team = {"m.chen", "j.park"}
        have = {r[0] for r in conn.execute(select(_u.c.user_id))}
        conn.execute(insert(_u), [{"user_id": u, "display_name": n, "email": u + "@example.internal",
                                   "role": ("admin" if u == "a.khan" else "risk_member" if u in risk_team else "user"),
                                   "active": True,
                                   "created_at": now, "created_by": SEED_USER, "updated_at": now,
                                   "updated_by": SEED_USER, "version": 1} for u, n in names.items() if u not in have])
        # A couple of explicit grants so scoped users have something to see.
        conn.execute(insert(application_access), [
            {"application_id": app_ids[0][0], "user_id": PEOPLE[3], "access": "write"},
            {"application_id": app_ids[2][0], "user_id": PEOPLE[3], "access": "read"},
        ])
    seed_initiatives(db)


def seed_initiatives(db: Database, rnd_seed: int = 11) -> dict:
    """Create focused initiatives and attach a realistic mix of existing risks.

    Safe to re-run: keeps initiative rows by code, refreshes their risk links.
    """
    from app.services.meta_service import invalidate_lookups
    rnd = random.Random(rnd_seed)
    now = utcnow()
    t0 = today()
    created = linked = 0
    with db.begin() as conn:
        # Drop earlier empty demo rows from manual UI tests (keep named seed codes).
        keep = {c for c, *_ in INITIATIVES}
        stale = [r[0] for r in conn.execute(select(initiative.c.id).where(~initiative.c.code.in_(keep)))]
        if stale:
            from app.db.tables import initiative_owner as _io
            conn.execute(delete(risk_initiative).where(risk_initiative.c.initiative_id.in_(stale)))
            conn.execute(delete(_io).where(_io.c.initiative_id.in_(stale)))
            conn.execute(delete(initiative).where(initiative.c.id.in_(stale)))
        open_codes = [r[0] for r in conn.execute(select(status.c.code).where(status.c.is_open == True))]  # noqa: E712
        existing = {r[0]: r[1] for r in conn.execute(select(initiative.c.code, initiative.c.id))}
        ids_by_code: dict[str, int] = {}
        for code, name, note, priority, months, color, _cats, _n in INITIATIVES:
            target = t0 + timedelta(days=30 * months)
            if code in existing:
                iid = existing[code]
                conn.execute(update(initiative).where(initiative.c.id == iid).values(
                    name=name, note=note, priority=priority, target_date=target, color=color,
                    active=True, updated_at=now, updated_by=SEED_USER))
            else:
                iid = conn.execute(insert(initiative).values(
                    code=code, name=name, note=note, priority=priority, target_date=target, color=color,
                    active=True, sort_order=0, created_at=now, created_by=SEED_USER,
                    updated_at=now, updated_by=SEED_USER, version=1)).inserted_primary_key[0]
                created += 1
            ids_by_code[code] = iid
            conn.execute(delete(risk_initiative).where(risk_initiative.c.initiative_id == iid))

        used: set[int] = set()
        for code, _name, _note, _pr, _mo, _col, cats, max_n in INITIATIVES:
            iid = ids_by_code[code]
            pool = [r[0] for r in conn.execute(
                select(risk.c.id).where(risk.c.archived_at.is_(None), risk.c.category_code.in_(cats))
                .order_by(risk.c.id)).all()]
            # Prefer open items so the board is useful, but keep some closed for progress %.
            open_pool = [r[0] for r in conn.execute(
                select(risk.c.id).where(risk.c.archived_at.is_(None), risk.c.category_code.in_(cats),
                                        risk.c.status_code.in_(open_codes or ["OPEN"]))
                .order_by(risk.c.id)).all()]
            closed_pool = [x for x in pool if x not in open_pool]
            rnd.shuffle(open_pool)
            rnd.shuffle(closed_pool)
            n_open = min(len(open_pool), max(8, int(max_n * 0.7)))
            n_closed = min(len(closed_pool), max_n - n_open)
            pick = []
            for rid in open_pool:
                if rid in used:
                    continue
                pick.append(rid)
                if len(pick) >= n_open:
                    break
            for rid in closed_pool:
                if rid in used or len(pick) >= n_open + n_closed:
                    break
                pick.append(rid)
            # Top up from any leftover risks if a category was thin.
            if len(pick) < max(6, max_n // 2):
                extra = [r[0] for r in conn.execute(
                    select(risk.c.id).where(risk.c.archived_at.is_(None)).order_by(risk.c.id)).all()]
                rnd.shuffle(extra)
                for rid in extra:
                    if rid in used or rid in pick:
                        continue
                    pick.append(rid)
                    if len(pick) >= max_n:
                        break
            if pick:
                conn.execute(insert(risk_initiative),
                             [{"risk_id": rid, "initiative_id": iid} for rid in pick])
                used.update(pick)
                linked += len(pick)

        # Ensure a few BLOCKED risks sit on the highest-priority initiative for demos.
        blocked = [r[0] for r in conn.execute(
            select(risk.c.id).where(risk.c.archived_at.is_(None), risk.c.status_code == "BLOCKED")
            .order_by(risk.c.id).limit(6)).all()]
        top = ids_by_code.get("pci-dss-2027")
        if top and blocked:
            have = {r[0] for r in conn.execute(
                select(risk_initiative.c.risk_id).where(risk_initiative.c.initiative_id == top,
                                                        risk_initiative.c.risk_id.in_(blocked)))}
            add = [{"risk_id": rid, "initiative_id": top} for rid in blocked if rid not in have]
            if add:
                conn.execute(insert(risk_initiative), add)
                linked += len(add)
    invalidate_lookups()
    return {"initiatives": len(ids_by_code), "created": created, "links": linked}
