# Lego: schema and configuration

Version 0030. Made from the table definitions by `manage.py schema-doc`, so don't edit it by hand.

## In short

| What | How many |
|---|---|
| Tables | 50: 49 of Lego's own, and one for the version |
| Links between tables the database enforces (foreign keys) | 23 |
| Triggers | 1: audit rows can't be changed or deleted |
| Views and stored procedures | None |
| Settings in the database | 15, besides the lists and Email |
| Settings in the file | 4: the database connection |

## Tables by group

| Group | What it is for | Tables |
|---|---|---|
| Streams and people | Who uses Lego, and which stream they belong to. A stream is a wall: people see only their own. | 4 |
| SWCIs | The software components and the people responsible for them. | 3 |
| Initiatives | Programmes such as Password Rotation. Each has its own columns, so a new one needs no change to the database. | 5 |
| Work | What a risk lead asked a SWCI to do, and everything that happened to it. | 3 |
| Scores | How well each SWCI delivered, per quarter, half year and year. | 2 |
| Email and notifications | What is sent, to whom, and what was sent. | 7 |
| Reports | Reports by email, once or on a schedule. | 3 |
| Lists and settings | What an admin can change without a new version of Lego. | 10 |
| Risk register | The register of risks. Hidden unless Risk register is on under Settings; nothing is deleted. | 11 |
| Audit | Who changed what. | 2 |

## All tables

Carried in: the folder that takes it to a new environment.

### Streams and people

| # | Table | What it does | Where it is used | Carried in |
|---|---|---|---|---|
| 1 | `app_user` | Everyone who may use Lego, with their role. Signing in comes from the company; what they may do comes from here. | Administration > Users & access | data/sample |
| 2 | `role_permission` | What the User role may do. The other roles are fixed in code. | Administration > Users & access | data/config |
| 3 | `team` | The streams. | Administration > Streams | data/sample |
| 4 | `team_member` | Who belongs to a stream, and their role in it. | Administration > Streams | data/sample |

### SWCIs

| # | Table | What it does | Where it is used | Carried in |
|---|---|---|---|---|
| 5 | `application` | The SWCIs, each in one stream. | Administration > SWCIs | data/sample |
| 6 | `swci_lead` | The lead and the delegates of each SWCI. | Administration > SWCIs, My work | data/sample |
| 7 | `application_access` | Extra access to one SWCI's risks, for people who don't own it. | Risk register | data/sample |

### Initiatives

| # | Table | What it does | Where it is used | Carried in |
|---|---|---|---|---|
| 8 | `initiative` | The initiatives. | Initiatives | data/sample |
| 9 | `initiative_owner` | Risk team people who drive an initiative. | Initiatives | data/sample |
| 10 | `initiative_schema` | The columns of one initiative: its own copy, so changing a template never touches live data. | Initiatives > columns | data/sample |
| 11 | `schema_template` | Saved sets of columns, to start a new initiative from. | Initiatives > templates | data/config |
| 12 | `initiative_item` | The rows of every initiative. Values of its own columns are in attributes. | Initiatives, Explorer | data/sample |

### Work

| # | Table | What it does | Where it is used | Carried in |
|---|---|---|---|---|
| 13 | `work_priority` | One piece of prioritised work, with its date, SWCI lead and state. | Priorities, My work, Control Tower | data/sample |
| 14 | `work_update` | The history of each piece of work: who did what, when, with which comment. | Work item | data/sample |
| 15 | `work_reminder` | Reminders already sent, so nobody gets the same one twice. | Runs by itself | Not carried |

### Scores

| # | Table | What it does | Where it is used | Carried in |
|---|---|---|---|---|
| 16 | `swci_score` | The final score of a period, fixed 3 days after it ended. It never changes afterwards. | Scorecard, My work | data/sample |
| 17 | `swci_score_note` | Comments on a score. | Scorecard | data/sample |

### Email and notifications

| # | Table | What it does | Where it is used | Carried in |
|---|---|---|---|---|
| 18 | `notification_setting` | Email, reminders and Teams. One row only. | Administration > Email | data/config |
| 19 | `mail_queue` | Every email waiting, sent or failed, with exactly what was sent. | Administration > Email | Not carried |
| 20 | `email_group` | Named groups of recipients. | Administration > Email groups | data/sample |
| 21 | `email_group_member` | Who is in an email group. | Administration > Email groups | data/sample |
| 22 | `inbox_item` | Messages inside Lego. | Inbox, bell | data/sample |
| 23 | `notification_rule` | When risk owners are reminded. | Administration > Risk notifications | data/config |
| 24 | `notification_delivery` | Risk reminders already sent. | Runs by itself | Not carried |

### Reports

| # | Table | What it does | Where it is used | Carried in |
|---|---|---|---|---|
| 25 | `report_template` | What a report contains. | Reports | data/config |
| 26 | `report_schedule` | When a report is sent, and to which groups. | Reports | data/sample |
| 27 | `report_run` | Every time a report was sent or failed. | Reports | Not carried |

### Lists and settings

| # | Table | What it does | Where it is used | Carried in |
|---|---|---|---|---|
| 28 | `app_setting` | Settings that differ from their defaults (see Configuration). | Administration > Settings | data/config |
| 29 | `value_list` | The dropdown lists, such as Region and Crew. | Administration > Value lists | data/config |
| 30 | `value_list_item` | The choices in each dropdown list. | Administration > Value lists | data/config |
| 31 | `category` | Risk categories. | Administration > Value lists | data/config |
| 32 | `severity` | Risk severities, with the days allowed to fix one. | Administration > Value lists | data/config |
| 33 | `status` | The statuses of a risk. | Administration > Lifecycle | data/config |
| 34 | `status_transition` | Which status may follow which, and what that step needs. | Administration > Lifecycle | data/config |
| 35 | `tag` | Labels for risks. | Administration > Value lists | data/config |
| 36 | `field_definition` | Extra fields on risks and SWCIs. | Administration > Custom fields | data/config |
| 37 | `saved_view` | Filters and columns people saved in the Risk Explorer. | Risk Explorer | Not carried |

### Risk register

| # | Table | What it does | Where it is used | Carried in |
|---|---|---|---|---|
| 38 | `risk` | The risks. | Risk Explorer | data/sample |
| 39 | `risk_application` | Which SWCIs a risk is about. | Risk | data/sample |
| 40 | `risk_tag` | The labels of a risk. | Risk | data/sample |
| 41 | `risk_initiative` | Risks that belong to an initiative. | Risk, Initiatives | data/sample |
| 42 | `risk_comment` | Comments on a risk. | Risk | data/sample |
| 43 | `risk_evidence` | Links and files attached to a risk. | Risk | data/sample |
| 44 | `risk_evidence_file` | What is in the attached files. Apart from risk_evidence, so lists stay fast. | Risk | data/sample |
| 45 | `risk_approval` | Steps that need a second person, waiting or decided. | Risk, Inbox | data/sample |
| 46 | `risk_follow` | Who follows which risk. | Risk | data/sample |
| 47 | `risk_snapshot` | Each risk's state per day, for trends. Filled by manage.py snapshot. | Risk Control Tower | Not carried |
| 48 | `import_batch` | Every bulk import of risks and how it went. | Risk import | Not carried |

### Audit

| # | Table | What it does | Where it is used | Carried in |
|---|---|---|---|---|
| 49 | `audit_event` | Every change. Rows can't be changed or deleted: a trigger in the database refuses it. | Administration > Audit log | Not carried |
| 50 | `alembic_version` | The version of these tables. One row; only the upgrades write it. | manage.py migrate | Not carried |

## Configuration

### 1. The file: server/config/app.yaml

The only configuration file. It says where the database is, and nothing else.

| Setting | Default | What it does |
|---|---|---|
| `database.url` | `(set for each environment)` | Where the database is and how to sign in to it. A password in it belongs in `LEGO_DB_URL` instead |
| `database.schema` | `lego` | Schema the tables are in |
| `database.pool_size` | `5` | Connections kept open |
| `database.echo` | `false` | Writes every SQL statement to the log, for looking for problems |

### 2. Settings in the database

Administration > Settings, table `app_setting`. Only values that differ from the default are stored. Settings marked No belong to one environment and are not carried.

| Setting | Default | What it does | Server variable that wins | Carried |
|---|---|---|---|---|
| `features.risks` | `false` | Shows the risk register's screens and reports | `LEGO_RISKS` | Yes |
| `policy.require_reason_on_due_date_extension` | `true` | Asks why when a risk's due date moves later |  | Yes |
| `policy.due_windows` | `[7, 15, 30]` | Steps shown for upcoming dates, in days |  | Yes |
| `directory.provider` | `"local"` | People search: local (Lego users) or ldap (Active Directory) | `LEGO_DIRECTORY_PROVIDER` | No |
| `directory.ldap.url` | (empty) | Active Directory server | `LEGO_LDAP_URL` | No |
| `directory.ldap.base_dn` | (empty) | Where the people are | `LEGO_LDAP_BASE_DN` | No |
| `directory.ldap.bind_dn` | (empty) | Service account | `LEGO_LDAP_BIND_DN` | No |
| `directory.ldap.user_id_attr` | `"sAMAccountName"` | Attribute with the login |  | No |
| `directory.ldap.display_name_attr` | `"displayName"` | Attribute with the name |  | No |
| `directory.ldap.email_attr` | `"mail"` | Attribute with the email |  | No |
| `directory.ldap.department_attr` | `"department"` | Attribute with the department |  | No |
| `directory.ldap.search_filter` | (standard filter) | How people are searched; {q} is what was typed |  | No |
| `directory.ldap.page_size` | `25` | Most results |  | No |
| `directory.ldap.timeout_seconds` | `5` | Seconds before giving up |  | No |
| `cors_origins` | (empty) | Other websites that may call Lego | `LEGO_CORS_ORIGINS` | No |

### 3. Environment variables on the server

They win over the file and the database. None is required. Those marked Only here can't be set anywhere else.

| Variable | What it does | Can be set elsewhere |
|---|---|---|
| `LEGO_DB_URL` | Database connection, instead of app.yaml | Yes |
| `LEGO_DB_SCHEMA` | Schema, instead of app.yaml | Yes |
| `LEGO_AUTH_MODE` | Sign-in: header (company sign-in, the default), dev (everyone is an admin: own machine only), or entra (not built yet) | Only here |
| `LEGO_LDAP_BIND_PASSWORD` | Password of the directory's service account | Only here |
| `LEGO_DEV_USER` | Who you are with dev sign-in | Only here |
| `LEGO_DEV_ROLES` | Roles with dev sign-in | Only here |
| `LEGO_RISKS` | Wins over features.risks | Yes |
| `LEGO_DIRECTORY_PROVIDER` | Wins over directory.provider | Yes |
| `LEGO_LDAP_URL` | Wins over directory.ldap.url | Yes |
| `LEGO_LDAP_BASE_DN` | Wins over directory.ldap.base_dn | Yes |
| `LEGO_LDAP_BIND_DN` | Wins over directory.ldap.bind_dn | Yes |
| `LEGO_CORS_ORIGINS` | Wins over cors_origins; separate with commas | Yes |
| `LEGO_BASE_URL` | Wins over the link under Administration > Email | Yes |
| `LEGO_SENDMAIL` | Wins over the mail program under Administration > Email | Yes |
| `LEGO_TEAMS_WEBHOOK` | Wins over the Teams address | Yes |
| `LEGO_CONFIG_DIR` | Folder holding app.yaml | Only here |
| `LEGO_EVIDENCE_DIR` | Where evidence files were kept before version 0029 | Only here |

### 4. What a new environment gets

See docs/new-environment.md.

| Folder | Tables | What | Loaded with |
|---|---|---|---|
| `data/config` | 14 | Lists, statuses, templates and settings, for every environment. Email arrives switched off, without addresses or passwords | `manage.py data load` |
| `data/sample` | 27 | People, streams, SWCIs, initiatives and work, to try Lego out. Never in production | `manage.py data load --sample` |
| Not carried | 9 | History and personal data of one environment: audit log, emails, reminders, saved views |  |
