"""Small data set for trying the whole life cycle: 6 SWCIs, 3 initiatives, people.

    python manage.py demo            # create it (first time)
    python manage.py demo --reset    # throw away what was tried and start again
    python manage.py demo --history  # only add sample past quarters, for the scorecard
    python manage.py demo --streams  # only add the second stream, with its own people and initiatives

Lives in its own database schema, ``lego_demo``; no other schema is ever touched.
Run the app on it with LEGO_DB_SCHEMA=lego_demo. Everything goes through the
services, so it is validated and audited like real entries.
"""
from __future__ import annotations

from datetime import timedelta

SCHEMA = "lego_demo"

# Risk team people appear in View as and can be assigned initiatives.
PEOPLE = [("b.lee", "Brian Lee", "user"),
          ("m.chen", "Mei Chen", "risk_member"), ("j.park", "Jin Park", "risk_member"),
          ("e.novak", "Elena Novak", "swci_lead"),
          ("r.fischer", "Rafael Fischer", "swci_lead"), ("s.okafor", "Simone Okafor", "swci_lead")]
SWCIS = [("SWCI-1001", "Order Router", "e.novak", "r.fischer"), ("SWCI-1002", "Smart Order Gateway", "e.novak", "s.okafor"),
         ("SWCI-1003", "Market Data Hub", "r.fischer", "e.novak"), ("SWCI-1004", "Settlement Engine", "r.fischer", "s.okafor"),
         ("SWCI-1005", "Risk Analytics", "s.okafor", "r.fischer"), ("SWCI-1006", "Legacy Reconciliation", "s.okafor", "e.novak")]


def C(label, type="text", options=(), required=False, help=None):
    return {"label": label, "type": type, "options": list(options), "required": required, "help": help}


# name, code, colour, what, days to target, key column, columns, rows per SWCI (values in column order; ints in dates = days from today)
INITIATIVES = [
    ("Password Rotation", "pwd-rotation", "#2563eb", "Rotate service account passwords that are older than policy allows.", 30, "Account", [
        C("Account", required=True), C("System", required=True), C("Account type", "dropdown", ["Service", "Database", "Application", "Break-glass"]),
        C("Environment", "dropdown", ["PROD", "UAT", "DEV"]), C("Last rotated", "date"), C("Expires on", "date"), C("Vaulted", "boolean"), C("Password age (days)", "number")],
     {"SWCI-1001": [("svc_ordrtr_db", "Oracle ORDPRD1", "Database", "PROD", -350, 15, False, 350), ("svc_ordrtr_mq", "IBM MQ", "Service", "PROD", -300, 20, True, 300)],
      "SWCI-1002": [("svc_sog_app", "Gateway hosts", "Application", "PROD", -361, 4, False, 361)],
      "SWCI-1003": [("svc_mdh_feed", "Feed handlers", "Service", "PROD", -340, 25, True, 340), ("svc_mdh_uat", "Feed handlers", "Service", "UAT", -365, 1, False, 365)],
      "SWCI-1004": [("svc_settle_db", "SQL Server STLPRD", "Database", "PROD", -355, 10, True, 355)],
      "SWCI-1005": [("svc_ra_batch", "Control-M", "Service", "PROD", -330, 35, False, 330)]}),
    ("Yearly Affirmations & Reviews", "affirmations-2026", "#7c3aed", "Scheduled yearly affirmations and reviews each SWCI has to complete.", 25, "Reference", [
        C("Reference", required=True), C("Review", "dropdown", ["User access review", "Disaster recovery plan", "Data classification", "Third-party inventory"], True),
        C("Period", "dropdown", ["FY2026", "FY2027"]), C("Last affirmed", "date"), C("Scheduled for", "date"), C("Evidence needed", "boolean"), C("What to affirm")],
     {"SWCI-1001": [("AFF-101", "User access review", "FY2026", -364, 10, True, "Every user and role on the list still needs access"),
                    ("AFF-102", "Disaster recovery plan", "FY2026", -350, 17, False, "The recovery plan and contacts are current")],
      "SWCI-1002": [("AFF-201", "User access review", "FY2026", -364, 10, True, "Every user and role on the list still needs access")],
      "SWCI-1003": [("AFF-301", "Data classification", "FY2026", -340, 14, False, "Data held is still classified correctly")],
      "SWCI-1004": [("AFF-401", "User access review", "FY2026", -364, 10, True, "Every user and role on the list still needs access"),
                    ("AFF-402", "Third-party inventory", "FY2026", -330, 20, False, "The vendor list is complete")],
      "SWCI-1005": [("AFF-501", "Disaster recovery plan", "FY2026", -355, 17, False, "The recovery plan and contacts are current")]}),
    ("Broadcom Exit", "broadcom-exit", "#d97706", "Move off Broadcom products before the contract ends.", 120, "Asset", [
        C("Asset", required=True), C("Product", "dropdown", ["VMware vSphere", "CA Workload Automation", "Symantec Endpoint", "Tanzu"], True), C("Version"),
        C("Replacement", "dropdown", ["OpenShift Virtualization", "Control-M", "Defender for Endpoint", "AKS", "Decommission"]),
        C("Migration wave", "dropdown", ["Wave 1", "Wave 2", "Wave 3"]), C("Licences", "number"), C("Licence ends", "date"), C("Plan", "url")],
     {"SWCI-1001": [("ordrtr-esx-01", "VMware vSphere", "7.0 U3", "OpenShift Virtualization", "Wave 1", 32, 90, "https://example.com/plan/1001")],
      "SWCI-1002": [("sog-tanzu-prd", "Tanzu", "2.4", "AKS", "Wave 1", 16, 90, None)],
      "SWCI-1003": [("mdh-esx-04", "VMware vSphere", "8.0", "OpenShift Virtualization", "Wave 2", 64, 120, "https://example.com/plan/1003")],
      "SWCI-1004": [("settle-autosys", "CA Workload Automation", "12.1", "Control-M", "Wave 2", 1, 120, None)],
      "SWCI-1005": [("ra-sep-agents", "Symantec Endpoint", "14.3", "Defender for Endpoint", "Wave 1", 40, 60, None), ("ra-esx-old", "VMware vSphere", "6.7", "Decommission", "Wave 1", 8, 60, None)]}),
]


# A second stream, to see that streams are walls: nothing and nobody is shared with the first.
STREAM2 = {"code": "payments", "name": "Payments Technology", "description": "A second stream: other people, other SWCIs", "color": "#2563eb"}
PEOPLE2 = [("p.costa", "Paula Costa", "user"), ("k.ito", "Kenji Ito", "risk_member"), ("l.meyer", "Lena Meyer", "risk_member"),
           ("d.ross", "Daniel Ross", "swci_lead"), ("a.silva", "Ana Silva", "swci_lead")]
SWCIS2 = [("SWCI-2001", "Payment Hub", "d.ross", "a.silva"), ("SWCI-2002", "SWIFT Gateway", "d.ross", "a.silva"),
          ("SWCI-2003", "Card Authorisation", "a.silva", "d.ross"), ("SWCI-2004", "Fraud Screening", "a.silva", "d.ross")]
INITIATIVES2 = [
    ("PCI DSS Remediation", "pci-remediation", "#c2366b", "Close the findings of the PCI assessment before the recertification.", 45, "Finding", [
        C("Finding", required=True), C("Requirement", "dropdown", ["3 Stored data", "6 Secure software", "8 Access", "10 Logging"], True),
        C("Component"), C("Raised on", "date"), C("Fix by", "date"), C("Compensating control", "boolean")],
     {"SWCI-2001": [("PCI-014", "10 Logging", "payhub-api", -60, 12, False), ("PCI-021", "8 Access", "payhub-admin", -45, 30, True)],
      "SWCI-2002": [("PCI-017", "6 Secure software", "swift-adapter", -60, 20, False)],
      "SWCI-2003": [("PCI-009", "3 Stored data", "card-vault", -75, 6, False), ("PCI-023", "8 Access", "card-vault", -40, 35, False)],
      "SWCI-2004": [("PCI-019", "10 Logging", "fraud-rules", -50, 25, False)]}),
    ("Java 8 Retirement", "java8-retirement", "#0d7f75", "Move every service off Java 8 before support ends.", 100, "Service", [
        C("Service", required=True), C("Runs on", "dropdown", ["WebLogic", "Tomcat", "Spring Boot"]), C("Target", "dropdown", ["Java 17", "Java 21", "Decommission"]),
        C("Started on", "date"), C("Support ends", "date"), C("Tests ready", "boolean")],
     {"SWCI-2001": [("payhub-batch", "WebLogic", "Java 21", None, 90, False)], "SWCI-2002": [("swift-router", "Tomcat", "Java 17", -10, 75, True)],
      "SWCI-2003": [("card-auth-core", "Spring Boot", "Java 21", -20, 60, True)], "SWCI-2004": [("fraud-legacy", "WebLogic", "Decommission", None, 80, False)]}),
]


def _tables(db) -> None:
    """All tables at the current version."""
    from app.db import build as tables
    have = tables.version(db)
    if have and have != tables.head():    # never fill tables that haven't been upgraded
        raise SystemExit("%s is at version %s. Run manage.py migrate with LEGO_DB_SCHEMA=%s first." % (SCHEMA, have, SCHEMA))
    tables.create_empty(db)


def build(reset: bool = False) -> str:
    from app.api.deps import Services
    from app.core.context import today
    from app.core.settings import load_settings
    from app.db import seed
    from app.db.engine import Database
    settings = load_settings()
    settings.database.schema_name = SCHEMA
    settings.auth.mode = "dev"
    db = Database(settings.database)
    if db.is_sqlite or db.schema != SCHEMA:
        raise SystemExit("The demo needs SQL Server; it only ever writes to the schema %s." % SCHEMA)
    _tables(db)
    if not seed.is_empty(db):
        if not reset:
            raise SystemExit("The demo data is already there. Use --reset to start again (only %s is cleared)." % SCHEMA)
        seed.reset(db)
    seed.seed_config(db)
    return populate(db, settings, today())


def add_history() -> str:
    """Sample past quarters for a demo that already exists. Only ever touches lego_demo, and only once."""
    from sqlalchemy import select
    from app.core.context import today
    from app.core.settings import load_settings
    from app.db.engine import Database
    from app.db.tables import application
    settings = load_settings()
    settings.database.schema_name = SCHEMA
    settings.auth.mode = "dev"
    db = Database(settings.database)
    if db.is_sqlite or db.schema != SCHEMA:
        raise SystemExit("Only for the demo schema %s." % SCHEMA)
    with db.read() as conn:
        apps = dict(conn.execute(select(application.c.swci, application.c.id).where(application.c.swci.in_([s[0] for s in SWCIS]))).all())
    missing = [x for x in SWCIS if x[0] not in apps]
    if missing:
        from app.api.deps import Services
        svc = Services.build(settings, db)
        admin = svc.users.resolve({"x-user": "dev.admin"})
        with db.read() as conn:
            stream = conn.execute(select(application.c.stream_id).where(application.c.swci == "SWCI-1001")).scalar()
        for swci, name, lead, delegate in missing:
            svc.prio.save_swci(admin, None, {"swci": swci, "name": name, "lead": lead, "delegates": [delegate], "stream_id": stream})
        apps = {c["swci"]: c["id"] for c in svc.prio.contacts(admin)["items"]}
    n = _history(db, apps, today())
    _join_final(db, settings, [apps[x[0]] for x in missing])
    return "%d SWCIs and %d past items added" % (len(missing), n)


def _join_final(db, settings, ids: list[int]) -> None:
    """Scores for sample SWCIs that came after a period was made final. What is final stays as it is."""
    import json
    from sqlalchemy import insert, select
    from app.core.context import utcnow
    from app.db.tables import swci_score
    from app.services import scoring
    from app.services.scores import Scores
    from app.services.work_priority import WorkPriorities
    svc = Scores(db, WorkPriorities(db, settings))
    with db.begin() as conn:
        for key in [x[0] for x in conn.execute(select(swci_score.c.period).distinct()).all()]:
            for a, rows in svc._rows(conn, key, ids).items():
                agg = scoring.aggregate(rows)
                conn.execute(insert(swci_score).values(application_id=a, period=key, score=agg["score"], items=agg["items"], lead=rows[0]["assignee"],
                                                       detail=json.dumps({"agg": agg, "rows": rows}), rules=scoring.RULES, frozen_at=utcnow()))


# SWCI -> per quarter, oldest first (a sixth entry is the running one): days late of each item, how many were sent back, working days to respond.
# CARELESS ones also send no updates and get things back twice.
CARELESS = {"SWCI-1006"}
PAST = {"SWCI-1001": [([0, 2, 0, 5], 1, 2), ([0, 0, 1, 0], 0, 1), ([0, 0, 0, 0], 0, 1), ([0, 0, 0, 0, 0], 0, 1), ([0, 0, 0, 0], 0, 1)],
        "SWCI-1002": [([0, 0, 3], 0, 1), ([0, 4, 0, 0], 1, 2), ([6, 0, 12, 0], 1, 3), ([9, 14, 0, 20], 2, 4), ([18, 7, 11, 25], 2, 4)],
        "SWCI-1003": [([0, 0, 8, 0], 1, 2), ([0, 3, 0], 0, 2), ([0, 0, 6, 0], 1, 1), ([0, 2, 0, 0], 0, 2), ([1, 0, 0, 4], 0, 1)],
        "SWCI-1004": [([20, 28, 12], 2, 5), ([15, 9, 22, 3], 1, 4), ([8, 4, 0, 11], 1, 3), ([0, 5, 0, 2], 1, 2), ([0, 0, 3, 0], 0, 1)],
        "SWCI-1005": [([0, 0], 0, 1), ([0, 1], 0, 1), ([0, 0, 9, 0], 1, 2), ([0, 0, 0], 0, 1), ([0, 2, 0], 0, 2)],
        "SWCI-1006": [([0, 9, 4, 12], 1, 3), ([14, 6, 21, 10], 2, 4), ([19, 25, 12, 30], 2, 4), ([24, 28, 33, 55], 3, 6), ([35, 40, 29, 70], 4, 7),
                      ([22, 24, 20], 3, 8)]}


def _history(db, apps: dict[str, int], t0) -> int:
    """Finished work of the past five quarters, as it would have been recorded. Its initiative is archived, so it clutters nothing."""
    from datetime import datetime, time, timezone
    from sqlalchemy import insert, select
    from app.core.context import utcnow
    from app.db.tables import application, initiative, initiative_item, work_priority as wp, work_update
    from app.services import scoring
    code = "past-work-sample"
    now = utcnow()
    with db.begin() as conn:
        who = dict(created_at=now, created_by="system:demo", updated_at=now, updated_by="system:demo", version=1)
        iid = conn.execute(select(initiative.c.id).where(initiative.c.code == code)).scalar()
        have = {x[0] for x in conn.execute(select(initiative_item.c.application_id).where(initiative_item.c.initiative_id == (iid or 0)).distinct()).all()}
        if not iid:
            iid = conn.execute(insert(initiative).values(code=code, name="Earlier work (sample history)", priority=3, color="#64748b", active=False, status="complete",
                                                     stream_id=conn.execute(select(application.c.stream_id).where(application.c.id == min(apps.values()))).scalar(),
                                                     sort_order=999, archived_at=now, archived_by="system:demo", **who)).inserted_primary_key[0]
        leads = {s[0]: s[2] for s in SWCIS}
        key = scoring.key_for(t0, "quarter")
        keys = []
        while len(keys) < 5:
            key = scoring.previous(key)
            keys.insert(0, key)
        keys.append(scoring.key_for(t0, "quarter"))
        n = 0

        def at(d, h=10):
            # Local working hours, stored as UTC like everything else.
            return datetime.combine(d, time(h)).astimezone(timezone.utc).replace(tzinfo=None)
        for swci, past in PAST.items():
            if apps[swci] in have:
                continue
            careless = swci in CARELESS
            for key, (late, back, resp) in zip(keys, past):
                start, _ = scoring.period(key)
                for i, days in enumerate(late):
                    due = start + timedelta(days=12 + 12 * i)
                    if due + timedelta(days=days + 2) >= t0:
                        continue            # hasn't happened yet
                    n += 1
                    given = due - timedelta(days=21)
                    title = "%s · check %d" % (scoring.label(key), i + 1)
                    rid = conn.execute(insert(initiative_item).values(initiative_id=iid, application_id=apps[swci], status="done", attributes="{}", due_date=due,
                                                                      **who)).inserted_primary_key[0]
                    heard, left = given, resp
                    while left:
                        heard += timedelta(days=1)
                        left -= heard.weekday() < 5
                    done = due + timedelta(days=days) if days else due - timedelta(days=1 + i % 3)
                    ev = [(at(given), "b.lee", "assigned", "assigned"), (at(heard), leads[swci], "accepted", "in_progress")]
                    ev += [(at(heard + timedelta(days=d)), leads[swci], "comment", "in_progress") for d in range(6, max(6, (done - heard).days), 6) if not careless]
                    ev.append((at(done), leads[swci], "status", "completed"))
                    if i < back:
                        ev += [(at(done, 15), "b.lee", "sent_back", "in_progress"), (at(done, 17), leads[swci], "status", "completed")]
                        if careless:
                            ev += [(at(done, 18), "b.lee", "sent_back", "in_progress"), (at(done, 19), leads[swci], "status", "completed")]
                    ev += [(at(done + timedelta(days=1)), "b.lee", "accepted", "completed"), (at(done + timedelta(days=2)), "b.lee", "external_closed", "verify"),
                           (at(done + timedelta(days=2), 11), "b.lee", "completed", "verify")]
                    pid = conn.execute(insert(wp).values(
                        application_id=apps[swci], kind="item", ref_id=rid, label="Earlier work (sample history)", title=title, rank=i + 1, due_date=due, original_due=due,
                        agreed_due=due, state="done", status="verify", assignee=leads[swci], assigned_by="b.lee", assigned_at=at(given), status_by=leads[swci],
                        status_at=at(done), signed_by="b.lee", signed_at=at(done + timedelta(days=2), 11), version=1)).inserted_primary_key[0]
                    conn.execute(insert(work_update), [{"priority_id": pid, "at": a, "actor": u, "action": x, "status": st, "comment": None} for a, u, x, st in ev])
    return n


def populate(db, settings, t0) -> str:
    """Fill an empty, configured database."""
    from app.api.deps import Services
    svc = Services.build(settings, db)
    svc.users._forget_users()
    admin = svc.users.resolve({"x-user": "dev.admin"})
    apps, rows = _stream(svc, admin, t0, {"code": "trading", "name": "Trading Technology", "description": "The SWCIs in this demo", "color": "#0f766e"},
                         PEOPLE, "b.lee", SWCIS, INITIATIVES, [["m.chen", "j.park"], ["j.park"], None], 0)
    _work(svc, "b.lee", apps, rows, t0, [("SWCI-1001", "AFF-101", 10, "Please affirm before the audit", None, None, None),
                                         ("SWCI-1001", "svc_ordrtr_db", 7, "Expires soon", "e.novak", "in_progress", "Change raised for the weekend"),
                                         ("SWCI-1002", "svc_sog_app", 4, "Most urgent", "e.novak", "blocked", "Waiting for the vault team to onboard the account"),
                                         ("SWCI-1003", "AFF-301", 14, None, "r.fischer", "affirmed", "Classification checked with the data owner")])
    _history(db, apps, t0)
    return "%d SWCIs, %d initiatives, %d rows, %d people (risk team: m.chen, j.park); second stream: %s" % (
        len(apps), len(INITIATIVES), len(rows), len(PEOPLE) + 1, _second(svc, admin, t0))


def _second(svc, admin, t0) -> str:
    apps, rows = _stream(svc, admin, t0, STREAM2, PEOPLE2, "p.costa", SWCIS2, INITIATIVES2, [["k.ito"], ["l.meyer", "k.ito"]], 100)
    _work(svc, "p.costa", apps, rows, t0, [("SWCI-2003", "PCI-009", 6, "Assessor comes back for this one", "a.silva", "in_progress", "Encryption change in review"),
                                           ("SWCI-2001", "PCI-014", 12, None, None, None, None),
                                           ("SWCI-2002", "swift-router", 40, None, "d.ross", "blocked", "Vendor adapter needs a Java 17 build"),
                                           ("SWCI-2004", "PCI-019", 18, None, "a.silva", "completed", "Audit log shipped to the central store")])
    return "%d SWCIs, %d initiatives, %d people (risk lead p.costa, risk team k.ito, l.meyer)" % (len(apps), len(INITIATIVES2), len(PEOPLE2))


def add_stream() -> str:
    """The second stream for a demo that already exists. Only ever adds, only to lego_demo, and only once."""
    from sqlalchemy import select
    from app.api.deps import Services
    from app.core.context import today
    from app.core.settings import load_settings
    from app.db.engine import Database
    from app.db.tables import app_user, application, initiative, team
    settings = load_settings()
    settings.database.schema_name = SCHEMA
    settings.auth.mode = "dev"
    db = Database(settings.database)
    if db.is_sqlite or db.schema != SCHEMA:
        raise SystemExit("Only for the demo schema %s." % SCHEMA)
    with db.read() as conn:
        for what, col, want in (("stream", team.c.code, [STREAM2["code"]]), ("person", app_user.c.user_id, [x[0] for x in PEOPLE2]),
                                ("SWCI", application.c.swci, [x[0] for x in SWCIS2]), ("initiative", initiative.c.code, [x[1] for x in INITIATIVES2])):
            hit = conn.execute(select(col).where(col.in_(want))).scalar()
            if hit:
                raise SystemExit("Nothing added: the %s %s is already there." % (what, hit))
    svc = Services.build(settings, db)
    return _second(svc, svc.users.resolve({"x-user": "dev.admin"}), today())


def _stream(svc, admin, t0, stream, people, risk_lead, swcis, initiatives, assigned, order) -> tuple[dict, dict]:
    """One stream with everything in it. Returns SWCI -> id and first column -> row id."""
    for u, n, role in people:
        svc.users.create(admin, {"user_id": u, "display_name": n, "email": u + "@example.internal", "role": role})
    stream = svc.teams.create(admin, stream)
    svc.teams.add_member(admin, stream["id"], risk_lead, "risk_lead")
    for u, _, role in people:
        if role == "risk_member":
            svc.teams.add_member(admin, stream["id"], u)
    apps = {swci: svc.prio.save_swci(admin, None, {"swci": swci, "name": name, "lead": lead, "delegates": [delegate], "stream_id": stream["id"]})["id"]
            for swci, name, lead, delegate in swcis}
    rows = {}
    for i, (name, code, color, note, days, key, cols, data) in enumerate(initiatives):
        owners = assigned[i]
        # Sample data: nobody is emailed about it.
        body = {"name": name, "code": code, "note": note, "color": color, "priority": i + 1, "sort_order": order + i * 10,
                "target_date": t0 + timedelta(days=days), "stream_id": stream["id"], "email": False}
        if owners:
            body["owners"] = owners
        iid = svc.initiatives.create(admin, body)["id"]
        sch = svc.idata.save_schema(admin, iid, {"columns": cols, "key_column": key, "version": 0})
        keys = [c["key"] for c in sch["columns"]]
        # One template per initiative, so a new one can start from it.
        svc.idata.create_template(admin, {"name": name, "description": note, "from_initiative": iid})
        when = next(j for j, c in enumerate(cols) if c["label"] in ("Expires on", "Scheduled for", "Licence ends", "Fix by", "Support ends"))
        for swci, rr in data.items():
            for r in rr:
                attrs = {k: (t0 + timedelta(days=v)).isoformat() if c["type"] == "date" else v for k, c, v in zip(keys, cols, r) if v is not None}
                x = svc.idata.create_item(admin, iid, {"application_id": apps[swci], "due_date": attrs[keys[when]], "attributes": attrs})
                rows[r[0]] = x["id"]
    return apps, rows


def _work(svc, risk_lead, apps, rows, t0, given) -> None:
    """A few already prioritised by the risk lead, in different states; the rest is left to try out."""
    lead = svc.users.resolve({"x-user": risk_lead})
    for swci, key, days, note, who, status, comment in given:
        pid = svc.prio.prioritise(lead, apps[swci], {"due_date": (t0 + timedelta(days=days)).isoformat(), "note": note, "email": False,
                                                     "entries": [{"kind": "item", "ref_id": rows[key]}]})["ids"][0]
        if who:
            p = svc.users.resolve({"x-user": who})
            svc.prio.report(p, pid, {"status": status, "comment": comment, "version": svc.prio.detail(p, pid)["version"]})
