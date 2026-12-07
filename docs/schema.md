# Lego: schema and configuration

Version 0043. Made from the table definitions by `manage.py schema-doc`, so don't edit it by hand.

## In short

| What | How many |
|---|---|
| Tables | 54: 53 of Lego's own, and one for the version |
| Links between tables the database enforces (foreign keys) | 25 |
| Triggers | 1: audit rows can't be changed or deleted |
| Views and stored procedures | None |
| Settings in the database | 19, besides the lists and Email |
| Settings in the file | 6: the database connection |

## Tables by group

| Group | What it is for | Tables |
|---|---|---|
| Streams and people | Who uses Lego, and which stream they belong to. A stream is a wall: people see only their own. | 8 |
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
| 1 | `app_user` | Everyone who may use Lego, with their role and short login name. With password sign-in on, also a salted one-way hash of their password (never the password). | Administration > Users & access | data/sample |
| 2 | `user_session` | Browsers signed in with a password. Only a hash of the cookie is kept, so a copy of this table signs nobody in. | Sign-in | Not carried |
| 3 | `usage_event` | Where people go in Lego and for how long: screens opened, active minutes, features used, sign-ins. Kept 400 days. | Administration > Usage | Not carried |
| 4 | `role_permission` | What the User role may do. The other roles are fixed in code. | Administration > Users & access | data/config |
| 5 | `team` | The streams. | Administration > Streams | data/sample |
| 6 | `team_member` | Who belongs to a stream, and their role in it. | Administration > Streams | data/sample |
| 7 | `crew` | Groups of SWCIs inside a stream. Each SWCI is in at most one crew of its own stream. | Streams > a stream > Crews | data/sample |
| 8 | `crew_member` | Crew leads and members. People with the Crew access level work as risk team in their crews' streams. | Streams > a stream > Crews | data/sample |

### SWCIs

| # | Table | What it does | Where it is used | Carried in |
|---|---|---|---|---|
| 9 | `application` | The SWCIs, each in one stream. | Administration > SWCIs | data/sample |
| 10 | `swci_lead` | The lead and the delegates of each SWCI. | Administration > SWCIs, My work | data/sample |
| 11 | `application_access` | Extra access to one SWCI's risks, for people who don't own it. | Risk register | data/sample |

### Initiatives

| # | Table | What it does | Where it is used | Carried in |
|---|---|---|---|---|
| 12 | `initiative` | The initiatives. | Initiatives | data/sample |
| 13 | `initiative_owner` | Risk team people who drive an initiative. | Initiatives | data/sample |
| 14 | `initiative_schema` | The columns of one initiative: its own copy, so changing a template never touches live data. | Initiatives > columns | data/sample |
| 15 | `schema_template` | Saved sets of columns, to start a new initiative from. | Initiatives > templates | data/config |
| 16 | `initiative_item` | The rows of every initiative. Values of its own columns are in attributes. | Initiatives, Explorer | data/sample |

### Work

| # | Table | What it does | Where it is used | Carried in |
|---|---|---|---|---|
| 17 | `work_priority` | One piece of prioritised work, with its date, SWCI lead and state. | Priorities, My work, Control Tower | data/sample |
| 18 | `work_update` | The history of each piece of work: who did what, when, with which comment. | Work item | data/sample |
| 19 | `work_reminder` | Reminders already sent, so nobody gets the same one twice. | Runs by itself | Not carried |

### Scores

| # | Table | What it does | Where it is used | Carried in |
|---|---|---|---|---|
| 20 | `swci_score` | The final score of a period, fixed 3 days after it ended. It never changes afterwards. | Scorecard, My work | data/sample |
| 21 | `swci_score_note` | Comments on a score. | Scorecard | data/sample |

### Email and notifications

| # | Table | What it does | Where it is used | Carried in |
|---|---|---|---|---|
| 22 | `notification_setting` | Email, reminders and Teams. One row only. | Administration > Email | data/config |
| 23 | `mail_queue` | Every email waiting, sent or failed, with exactly what was sent. | Administration > Email | Not carried |
| 24 | `email_group` | Named groups of recipients. | Administration > Email groups | data/sample |
| 25 | `email_group_member` | Who is in an email group. | Administration > Email groups | data/sample |
| 26 | `inbox_item` | Messages inside Lego. | Inbox, bell | data/sample |
| 27 | `notification_rule` | When risk owners are reminded. | Administration > Risk notifications | data/config |
| 28 | `notification_delivery` | Risk reminders already sent. | Runs by itself | Not carried |

### Reports

| # | Table | What it does | Where it is used | Carried in |
|---|---|---|---|---|
| 29 | `report_template` | What a report contains. | Reports | data/config |
| 30 | `report_schedule` | When a report is sent, and to which groups. | Reports | data/sample |
| 31 | `report_run` | Every time a report was sent or failed. | Reports | Not carried |

### Lists and settings

| # | Table | What it does | Where it is used | Carried in |
|---|---|---|---|---|
| 32 | `app_setting` | Settings that differ from their defaults (see Configuration). | Administration > Settings | data/config |
| 33 | `value_list` | The dropdown lists, such as Region and Crew. | Administration > Value lists | data/config |
| 34 | `value_list_item` | The choices in each dropdown list. | Administration > Value lists | data/config |
| 35 | `category` | Risk categories. | Administration > Value lists | data/config |
| 36 | `severity` | Risk severities, with the days allowed to fix one. | Administration > Value lists | data/config |
| 37 | `status` | The statuses of a risk. | Administration > Lifecycle | data/config |
| 38 | `status_transition` | Which status may follow which, and what that step needs. | Administration > Lifecycle | data/config |
| 39 | `tag` | Labels for risks. | Administration > Value lists | data/config |
| 40 | `field_definition` | Extra fields on risks and SWCIs. | Administration > Custom fields | data/config |
| 41 | `saved_view` | Filters and columns people saved in the Risk Explorer. | Risk Explorer | Not carried |

### Risk register

| # | Table | What it does | Where it is used | Carried in |
|---|---|---|---|---|
| 42 | `risk` | The risks. | Risk Explorer | data/sample |
| 43 | `risk_application` | Which SWCIs a risk is about. | Risk | data/sample |
| 44 | `risk_tag` | The labels of a risk. | Risk | data/sample |
| 45 | `risk_initiative` | Risks that belong to an initiative. | Risk, Initiatives | data/sample |
| 46 | `risk_comment` | Comments on a risk. | Risk | data/sample |
| 47 | `risk_evidence` | Links and files attached to a risk. | Risk | data/sample |
| 48 | `risk_evidence_file` | What is in the attached files. Apart from risk_evidence, so lists stay fast. | Risk | data/sample |
| 49 | `risk_approval` | Steps that need a second person, waiting or decided. | Risk, Inbox | data/sample |
| 50 | `risk_follow` | Who follows which risk. | Risk | data/sample |
| 51 | `risk_snapshot` | Each risk's state per day, for trends. Filled by manage.py snapshot. | Risk Control Tower | Not carried |
| 52 | `import_batch` | Every bulk import of risks and how it went. | Risk import | Not carried |

### Audit

| # | Table | What it does | Where it is used | Carried in |
|---|---|---|---|---|
| 53 | `audit_event` | Every change. Rows can't be changed or deleted: a trigger in the database refuses it. | Administration > Audit log | Not carried |
| 54 | `alembic_version` | The version of these tables. One row; only the upgrades write it. | manage.py migrate | Not carried |

## Configuration

### 1. The file: server/config/app.yaml

The only configuration file. It says where the database is, and nothing else.

| Setting | Default | What it does |
|---|---|---|
| `database.url` | `(set for each environment)` | Where the database is and how to sign in to it. A password in it may be plain text, or `${key}` from a passwords file, or `LEGO_DB_URL` |
| `database.connection_string` | `(none)` | A plain ODBC connection string instead of the url, as in Seek; wins over the url. `${key}` comes from a passwords file |
| `database.password_properties_file` | `config/passwords.properties` | Passwords file for `${key}`, when that file exists. Otherwise passwords.properties in this folder. `LEGO_PROPERTIES_FILE` wins when that file exists |
| `database.schema` | `lego` | Schema the tables are in |
| `database.pool_size` | `5` | Connections kept open |
| `database.echo` | `false` | Writes every SQL statement to the log, for looking for problems |

### 2. Settings in the database

Administration > Settings, table `app_setting`. Only values that differ from the default are stored. Settings marked No belong to one environment and are not carried.

| Setting | Default | What it does | Server variable that wins | Carried |
|---|---|---|---|---|
| `auth.passwords` | `false` | Password sign-in: everyone signs in with their login name and a password | `LEGO_AUTH_PASSWORDS` | No |
| `auth.session_hours` | `12` | Hours someone stays signed in |  | No |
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
| `support.url` | (empty) | Where Get support in About and Help goes: a web page or an email address |  | Yes |
| `chase.escalate_after` | `0` | Days overdue and not reported before the stream leads and risk leads are told (Administration > Email > Reminders); 0 never |  | Yes |

### 3. Environment variables on the server

They win over the file and the database. None is required. Those marked Only here can't be set anywhere else.

| Variable | What it does | Can be set elsewhere |
|---|---|---|
| `LEGO_DB_URL` | Database connection, instead of app.yaml | Yes |
| `LEGO_DB_SCHEMA` | Schema, instead of app.yaml | Yes |
| `LEGO_PROPERTIES_FILE` | Passwords file for ${key}, when that file exists. Otherwise the file named in app.yaml, otherwise passwords.properties next to app.yaml, otherwise the password written in app.yaml | Only here |
| `LEGO_AUTH_MODE` | Sign-in: header (company sign-in, the default), dev (everyone is an admin: own machine only), or entra (not built yet) | Only here |
| `LEGO_AUTH_PASSWORDS` | Password sign-in on or off, whatever Administration > Settings says (false: the way back in when locked out) | Only here |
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
| `data/sample` | 29 | People, streams, SWCIs, initiatives and work, to try Lego out. Never in production | `manage.py data load --sample` |
| Not carried | 11 | History and personal data of one environment: audit log, emails, reminders, saved views |  |
