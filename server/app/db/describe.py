"""The schema and configuration reference: docs/schema.md and docs/schema.html (manage.py schema-doc).

High level: what each table and setting is for. Columns are in schema/lego_schema.sql.
A test fails when a table, setting or variable has no meaning, or the files are out of date.
"""
from __future__ import annotations

import html
import json
import re
from pathlib import Path

from app.core.settings import Settings
from app.db import build
from app.db.datafiles import BLANK, CONFIG, SAMPLE
from app.db.tables import metadata

DOCS = Path(__file__).resolve().parents[3] / "docs"
_D = build.DIALECT

# group -> what it is for, and its tables: what each does, where it is used.
GROUPS = [
    ("Streams and people", "Who uses Lego, and which stream they belong to. A stream is a wall: people see only their own.", {
        "app_user": ("Everyone who may use Lego, with their role and short login name. With password sign-in on, also a salted one-way hash of their password (never the password).", "Administration > Users & access"),
        "user_session": ("Browsers signed in with a password. Only a hash of the cookie is kept, so a copy of this table signs nobody in.", "Sign-in"),
        "usage_event": ("Where people go in Lego and for how long: screens opened, active minutes, features used, sign-ins. Kept 400 days.", "Administration > Usage"),
        "role_permission": ("What the User role may do. The other roles are fixed in code.", "Administration > Users & access"),
        "team": ("The streams.", "Administration > Streams"),
        "team_member": ("Who belongs to a stream, and their role in it.", "Administration > Streams"),
        "crew": ("Groups of SWCIs inside a stream. Each SWCI is in at most one crew of its own stream.", "Streams > a stream > Crews"),
        "crew_member": ("Crew leads and members. People with the Crew access level work as risk team in their crews' streams.", "Streams > a stream > Crews"),
    }),
    ("SWCIs", "The software components and the people responsible for them.", {
        "application": ("The SWCIs, each in one stream.", "Administration > SWCIs"),
        "swci_lead": ("The lead and the delegates of each SWCI.", "Administration > SWCIs, My work"),
        "application_access": ("Extra access to one SWCI's risks, for people who don't own it.", "Risk register"),
    }),
    ("Initiatives", "Programmes such as Password Rotation. Each has its own columns, so a new one needs no change to the database.", {
        "initiative": ("The initiatives.", "Initiatives"),
        "initiative_owner": ("Risk team people who drive an initiative.", "Initiatives"),
        "initiative_schema": ("The columns of one initiative: its own copy, so changing a template never touches live data.", "Initiatives > columns"),
        "schema_template": ("Saved sets of columns, to start a new initiative from.", "Initiatives > templates"),
        "initiative_item": ("The rows of every initiative. Values of its own columns are in attributes.", "Initiatives, Explorer"),
    }),
    ("Work", "What a risk lead asked a SWCI to do, and everything that happened to it.", {
        "work_priority": ("One piece of prioritised work, with its date, SWCI lead and state.", "Priorities, My work, Control Tower"),
        "work_update": ("The history of each piece of work: who did what, when, with which comment.", "Work item"),
        "work_reminder": ("Reminders already sent, so nobody gets the same one twice.", "Runs by itself"),
    }),
    ("Scores", "How well each SWCI delivered, per quarter, half year and year.", {
        "swci_score": ("The final score of a period, fixed 3 days after it ended. It never changes afterwards.", "Scorecard, My work"),
        "swci_score_note": ("Comments on a score.", "Scorecard"),
    }),
    ("Email and notifications", "What is sent, to whom, and what was sent.", {
        "notification_setting": ("Email, reminders and Teams. One row only.", "Administration > Email"),
        "mail_queue": ("Every email waiting, sent or failed, with exactly what was sent.", "Administration > Email"),
        "email_group": ("Named groups of recipients.", "Administration > Email groups"),
        "email_group_member": ("Who is in an email group.", "Administration > Email groups"),
        "inbox_item": ("Messages inside Lego.", "Inbox, bell"),
        "notification_rule": ("When risk owners are reminded.", "Administration > Risk notifications"),
        "notification_delivery": ("Risk reminders already sent.", "Runs by itself"),
    }),
    ("Reports", "Reports by email, once or on a schedule.", {
        "report_template": ("What a report contains.", "Reports"),
        "report_schedule": ("When a report is sent, and to which groups.", "Reports"),
        "report_run": ("Every time a report was sent or failed.", "Reports"),
    }),
    ("Lists and settings", "What an admin can change without a new version of Lego.", {
        "app_setting": ("Settings that differ from their defaults (see Configuration).", "Administration > Settings"),
        "value_list": ("The dropdown lists, such as Region and Crew.", "Administration > Value lists"),
        "value_list_item": ("The choices in each dropdown list.", "Administration > Value lists"),
        "category": ("Risk categories.", "Administration > Value lists"),
        "severity": ("Risk severities, with the days allowed to fix one.", "Administration > Value lists"),
        "status": ("The statuses of a risk.", "Administration > Lifecycle"),
        "status_transition": ("Which status may follow which, and what that step needs.", "Administration > Lifecycle"),
        "tag": ("Labels for risks.", "Administration > Value lists"),
        "field_definition": ("Extra fields on risks and SWCIs.", "Administration > Custom fields"),
        "saved_view": ("Filters and columns people saved in the Risk Explorer.", "Risk Explorer"),
    }),
    ("Risk register", "The register of risks. Hidden unless Risk register is on under Settings; nothing is deleted.", {
        "risk": ("The risks.", "Risk Explorer"),
        "risk_application": ("Which SWCIs a risk is about.", "Risk"),
        "risk_tag": ("The labels of a risk.", "Risk"),
        "risk_initiative": ("Risks that belong to an initiative.", "Risk, Initiatives"),
        "risk_comment": ("Comments on a risk.", "Risk"),
        "risk_evidence": ("Links and files attached to a risk.", "Risk"),
        "risk_evidence_file": ("What is in the attached files. Apart from risk_evidence, so lists stay fast.", "Risk"),
        "risk_approval": ("Steps that need a second person, waiting or decided.", "Risk, Inbox"),
        "risk_follow": ("Who follows which risk.", "Risk"),
        "risk_snapshot": ("Each risk's state per day, for trends. Filled by manage.py snapshot.", "Risk Control Tower"),
        "import_batch": ("Every bulk import of risks and how it went.", "Risk import"),
    }),
    ("Audit", "Who changed what.", {
        "audit_event": ("Every change. Rows can't be changed or deleted: a trigger in the database refuses it.", "Administration > Audit log"),
        "alembic_version": ("The version of these tables. One row; only the upgrades write it.", "manage.py migrate"),
    }),
]

FILE = [("database.url", "Where the database is and how to sign in to it. A password in it may be plain text, or `${key}` from a passwords file, or `LEGO_DB_URL`"),
        ("database.connection_string", "A plain ODBC connection string instead of the url, as in Seek; wins over the url. `${key}` comes from a passwords file"),
        ("database.password_properties_file", "Passwords file for `${key}`, when that file exists. Otherwise passwords.properties in this folder. `LEGO_PROPERTIES_FILE` wins when that file exists"), ("database.schema", "Schema the tables are in"),
        ("database.pool_size", "Connections kept open"), ("database.echo", "Writes every SQL statement to the log, for looking for problems")]
SETTING = {"auth.passwords": "Password sign-in: everyone signs in with their login name and a password", "auth.session_hours": "Hours someone stays signed in", "features.risks": "Shows the risk register's screens and reports", "policy.require_reason_on_due_date_extension": "Asks why when a risk's due date moves later", "policy.due_windows": "Steps shown for upcoming dates, in days",
           "directory.provider": "People search: local (Lego users) or ldap (Active Directory)", "directory.ldap.url": "Active Directory server", "directory.ldap.base_dn": "Where the people are", "directory.ldap.bind_dn": "Service account",
           "directory.ldap.user_id_attr": "Attribute with the login", "directory.ldap.display_name_attr": "Attribute with the name", "directory.ldap.email_attr": "Attribute with the email", "directory.ldap.department_attr": "Attribute with the department",
           "directory.ldap.search_filter": "How people are searched; {q} is what was typed", "directory.ldap.page_size": "Most results", "directory.ldap.timeout_seconds": "Seconds before giving up", "cors_origins": "Other websites that may call Lego", "support.url": "Where Get support in About and Help goes: a web page or an email address", "chase.escalate_after": "Days overdue and not reported before the stream leads and risk leads are told (Administration > Email > Reminders); 0 never"}
ENV = [("LEGO_DB_URL", "Database connection, instead of app.yaml", "No"), ("LEGO_DB_SCHEMA", "Schema, instead of app.yaml", "No"), ("LEGO_PROPERTIES_FILE", "Passwords file for ${key}, when that file exists. Otherwise the file named in app.yaml, otherwise passwords.properties next to app.yaml, otherwise the password written in app.yaml", "Only here"), ("LEGO_AUTH_MODE", "Sign-in: header (company sign-in, the default), dev (everyone is an admin: own machine only), or entra (not built yet)", "Only here"), ("LEGO_AUTH_PASSWORDS", "Password sign-in on or off, whatever Administration > Settings says (false: the way back in when locked out)", "Only here"),
       ("LEGO_LDAP_BIND_PASSWORD", "Password of the directory's service account", "Only here"), ("LEGO_DEV_USER", "Who you are with dev sign-in", "Only here"), ("LEGO_DEV_ROLES", "Roles with dev sign-in", "Only here"),
       ("LEGO_RISKS", "Wins over features.risks", "No"), ("LEGO_DIRECTORY_PROVIDER", "Wins over directory.provider", "No"), ("LEGO_LDAP_URL", "Wins over directory.ldap.url", "No"), ("LEGO_LDAP_BASE_DN", "Wins over directory.ldap.base_dn", "No"),
       ("LEGO_LDAP_BIND_DN", "Wins over directory.ldap.bind_dn", "No"), ("LEGO_CORS_ORIGINS", "Wins over cors_origins; separate with commas", "No"), ("LEGO_BASE_URL", "Wins over the link under Administration > Email", "No"), ("LEGO_SENDMAIL", "Wins over the mail program under Administration > Email", "No"),
       ("LEGO_TEAMS_WEBHOOK", "Wins over the Teams address", "No"), ("LEGO_CONFIG_DIR", "Folder holding app.yaml", "Only here"), ("LEGO_EVIDENCE_DIR", "Where evidence files were kept before version 0029", "Only here")]


def content() -> list[tuple]:
    """('h1'|'h2'|'h3'|'p'|'table', ...) in order."""
    from app.services.config_service import ENV as LOCKS, KEYS, LOCAL, get_at
    names = [n for _, _, ts in GROUPS for n in ts]
    links = sum(len(t.foreign_keys) for t in metadata.tables.values())
    carried = lambda n: "data/config" if n in CONFIG else "data/sample" if n in SAMPLE else "Not carried"
    b, what = Settings(), {n: x for _, _, ts in GROUPS for n, x in ts.items()}
    out = [("h1", "Lego: schema and configuration"),
           ("p", "Version %s. Made from the table definitions by `manage.py schema-doc`, so don't edit it by hand." % build.head()),
           ("h2", "In short"),
           ("table", ["What", "How many"], [["Tables", "%d: %d of Lego's own, and one for the version" % (len(names), len(names) - 1)], ["Links between tables the database enforces (foreign keys)", str(links)],
                                            ["Triggers", "1: audit rows can't be changed or deleted"], ["Views and stored procedures", "None"],
                                            ["Settings in the database", "%d, besides the lists and Email" % len(KEYS)], ["Settings in the file", "%d: the database connection" % len(FILE)]]),
           ("h2", "Tables by group"),
           ("table", ["Group", "What it is for", "Tables"], [[g, about, str(len(ts))] for g, about, ts in GROUPS]),
           ("h2", "All tables"),
           ("p", "Carried in: the folder that takes it to a new environment.")]
    i = 0
    for g, _, ts in GROUPS:
        out += [("h3", g), ("table", ["#", "Table", "What it does", "Where it is used", "Carried in"],
                           [[str(i + k + 1), "`%s`" % n, *x, carried(n)] for k, (n, x) in enumerate(ts.items())])]
        i += len(ts)
    out += [("h2", "Configuration"), ("h3", "1. The file: server/config/app.yaml"), ("p", "The only configuration file. It says where the database is, and nothing else."),
            ("table", ["Setting", "Default", "What it does"], [[("`%s`" % k), "`%s`" % {"database.url": "(set for each environment)", "database.connection_string": "(none)", "database.password_properties_file": "config/passwords.properties", "database.schema": b.database.schema_name, "database.pool_size": b.database.pool_size, "database.echo": "false"}[k], d] for k, d in FILE]),
            ("h3", "2. Settings in the database"), ("p", "Administration > Settings, table `app_setting`. Only values that differ from the default are stored. Settings marked No belong to one environment and are not carried."),
            ("table", ["Setting", "Default", "What it does", "Server variable that wins", "Carried"], [["`%s`" % k, "(standard filter)" if k.endswith("search_filter") else "`%s`" % json.dumps(get_at(b, k)) if get_at(b, k) not in ("", []) else "(empty)", SETTING.get(k, ""), "`%s`" % LOCKS[k] if k in LOCKS else "", "No" if k.startswith(LOCAL) else "Yes"] for k in KEYS]),
            ("h3", "3. Environment variables on the server"), ("p", "They win over the file and the database. None is required. Those marked Only here can't be set anywhere else."),
            ("table", ["Variable", "What it does", "Can be set elsewhere"], [["`%s`" % k, d, "Only here" if x == "Only here" else "Yes"] for k, d, x in ENV]),
            ("h3", "4. What a new environment gets"), ("p", "See docs/new-environment.md."),
            ("table", ["Folder", "Tables", "What", "Loaded with"], [
                ["`data/config`", str(len(CONFIG)), "Lists, statuses, templates and settings, for every environment. Email arrives switched off, without addresses or passwords", "`manage.py data load`"],
                ["`data/sample`", str(len(SAMPLE)), "People, streams, SWCIs, initiatives and work, to try Lego out. Never in production", "`manage.py data load --sample`"],
                ["Not carried", str(len(set(names) - set(CONFIG + SAMPLE))), "History and personal data of one environment: audit log, emails, reminders, saved views", ""]])]
    return out


def markdown() -> str:
    cell = lambda s: s.replace("|", "\\|")
    out = []
    for x in content():
        if x[0] == "table":
            out += ["| " + " | ".join(x[1]) + " |", "|" + "---|" * len(x[1])] + ["| " + " | ".join(cell(c) for c in r) + " |" for r in x[2]] + [""]
        else:
            out += [{"h1": "# ", "h2": "## ", "h3": "### ", "p": ""}[x[0]] + x[1], ""]
    return "\n".join(out)


def page() -> str:
    """One file that opens in any browser, can be searched, printed, or opened in Word."""
    def cell(s):
        s = html.escape(s, quote=False)
        s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
        return re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", s)
    body, nav = [], []
    for x in content():
        if x[0] == "table":
            body.append('<div class="t"><table><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>' % (
                "".join("<th>%s</th>" % h for h in x[1]), "\n".join("<tr>%s</tr>" % "".join("<td>%s</td>" % cell(c) for c in r) for r in x[2])))
        elif x[0] == "p":
            body.append("<p>%s</p>" % cell(x[1]))
        else:
            at = x[2] if len(x) > 2 else re.sub(r"\W+", "-", x[1].lower()).strip("-")
            if x[0] == "h2":
                nav.append('<a href="#%s">%s</a>' % (at, x[1]))
            body.append('<%s id="%s">%s</%s>' % (x[0], at, html.escape(x[1]), x[0]))
    return """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Lego: schema and configuration</title>
<style>
body { margin: 0; background: #f4f5f8; color: #1a2032; font: 14px/1.5 "Segoe UI", system-ui, sans-serif; }
nav { position: sticky; top: 0; z-index: 2; display: flex; flex-wrap: wrap; align-items: center; gap: 2px 14px; padding: 10px 24px; background: #fff; border-bottom: 1px solid #e1e4ec; } nav a { color: #4a5468; text-decoration: none; font-weight: 600; font-size: 13px; } nav a:hover { color: #e60000; }
nav input { margin-left: auto; width: 230px; max-width: 100%; height: 30px; box-sizing: border-box; padding: 0 12px; border: 1px solid #d5d9e4; border-radius: 999px; font: inherit; }
main { max-width: 1240px; margin: 0 auto; padding: 24px; } h1 { margin: 0; font-size: 28px; } h2 { margin: 40px 0 6px; font-size: 21px; scroll-margin-top: 100px; } h3 { margin: 26px 0 4px; font-size: 16px; scroll-margin-top: 100px; } p { margin: 0 0 10px; color: #4a5468; }
.t { margin: 0 0 12px; overflow-x: auto; border: 1px solid #e1e4ec; border-radius: 12px; background: #fff; } table { width: 100%; border-collapse: collapse; } th { text-align: left; padding: 7px 12px; background: #eef0f5; color: #4a5468; font-size: 12.5px; white-space: nowrap; } td { padding: 6px 12px; border-top: 1px solid #eef0f5; vertical-align: top; overflow-wrap: anywhere; min-width: 60px; }
td:first-child { min-width: 20px; } code { font: 12.5px Consolas, monospace; color: #b3000c; } .hide { display: none; }
@media print { nav { display: none; } body { background: #fff; font-size: 11px; } main { max-width: none; padding: 0; } .t { overflow: visible; } tr { break-inside: avoid; } h2, h3 { break-after: avoid; } thead { display: table-header-group; } }
</style></head><body>
<nav>""" + "".join(nav) + """<input type="search" placeholder="Find a table or setting" aria-label="Find"></nav>
<main>
""" + "\n".join(body) + """
</main>
<script>
document.querySelector('nav input').addEventListener('input', function () {
  var words = this.value.toLowerCase().split(/\\s+/).filter(Boolean), title = '';
  document.querySelectorAll('main > *').forEach(function (x) {
    if (x.tagName === 'H3') title = x.textContent.toLowerCase();
    if (x.tagName === 'H2') title = '';
    if (!x.classList.contains('t')) { x.classList.toggle('hide', words.length > 0); return; }
    var any = false, whole = words.length && title && words.every(function (w) { return title.indexOf(w) >= 0; });
    x.querySelectorAll('tbody tr').forEach(function (r) { var s = (title + ' ' + r.textContent).toLowerCase(); var ok = whole || words.every(function (w) { return s.indexOf(w) >= 0; }); r.classList.toggle('hide', !ok); any = any || ok; });
    x.classList.toggle('hide', !any);
    if (any && words.length) { var p = x.previousElementSibling; while (p && p.tagName !== 'H3' && p.tagName !== 'H2') p = p.previousElementSibling; if (p) p.classList.remove('hide'); }
  });
});
</script></body></html>
"""


def write(root: Path = DOCS) -> list[Path]:
    root.mkdir(parents=True, exist_ok=True)
    out = [(root / "schema.md", markdown()), (root / "schema.html", page())]
    for f, t in out:
        f.write_text(t, encoding="utf-8", newline="\n")
    return [f for f, _ in out]
