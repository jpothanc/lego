/*
 * Lego - full SQL Server schema (platform)
 * Generated: 2026-11-27 05:45 UTC
 * Target schema: [lego]
 * Alembic head: 0016
 *
 * Apply to an EMPTY database (UAT / new env):
 *   sqlcmd -S <server> -d <database> -E -i lego_full_schema_mssql.sql
 *
 * Creates objects only (no seed / config / sample data).
 * After apply, run:  manage.py seed --config-only
 * (or full seed on non-prod) and start the API.
 *
 * For an existing DB that already has older Lego objects, prefer
 *   manage.py migrate
 * instead of this script.
 */

IF SCHEMA_ID(N'lego') IS NULL EXEC(N'CREATE SCHEMA [lego]');
GO

-- --- app_user ---
CREATE TABLE lego.app_user (
	id INTEGER NOT NULL IDENTITY, 
	user_id NVARCHAR(128) NOT NULL, 
	display_name NVARCHAR(200) NOT NULL, 
	email NVARCHAR(256) NULL, 
	role VARCHAR(20) NOT NULL, 
	active BIT NOT NULL DEFAULT '1', 
	last_seen_at DATETIME NULL, 
	created_at DATETIME NOT NULL, 
	created_by NVARCHAR(128) NOT NULL, 
	updated_at DATETIME NOT NULL, 
	updated_by NVARCHAR(128) NOT NULL, 
	version INTEGER NOT NULL DEFAULT '1', 
	CONSTRAINT pk_app_user PRIMARY KEY (id), 
	CONSTRAINT uq_app_user_user_id UNIQUE (user_id)
);
GO

-- --- application ---
CREATE TABLE lego.application (
	id INTEGER NOT NULL IDENTITY, 
	swci VARCHAR(60) NOT NULL, 
	name NVARCHAR(200) NOT NULL, 
	description NVARCHAR(2000) NULL, 
	owner NVARCHAR(128) NULL, 
	engineering_team NVARCHAR(200) NULL, 
	business_area NVARCHAR(200) NULL, 
	region NVARCHAR(60) NULL, 
	criticality VARCHAR(20) NULL, 
	lifecycle VARCHAR(30) NOT NULL DEFAULT 'active', 
	stream_id INTEGER NULL, 
	attributes NTEXT NOT NULL DEFAULT '{}', 
	created_at DATETIME NOT NULL, 
	created_by NVARCHAR(128) NOT NULL, 
	updated_at DATETIME NOT NULL, 
	updated_by NVARCHAR(128) NOT NULL, 
	version INTEGER NOT NULL DEFAULT '1', 
	CONSTRAINT pk_application PRIMARY KEY (id), 
	CONSTRAINT uq_application_swci UNIQUE (swci)
);
GO

CREATE INDEX ix_application_owner ON lego.application (owner);
GO

CREATE INDEX ix_application_stream ON lego.application (stream_id);
GO

-- --- audit_event ---
CREATE TABLE lego.audit_event (
	id BIGINT NOT NULL IDENTITY, 
	occurred_at DATETIME NOT NULL, 
	actor NVARCHAR(128) NOT NULL, 
	entity_type VARCHAR(40) NOT NULL, 
	entity_id VARCHAR(60) NOT NULL, 
	action VARCHAR(40) NOT NULL, 
	changes NTEXT NULL, 
	reason NVARCHAR(1000) NULL, 
	correlation_id VARCHAR(64) NULL, 
	client_ip VARCHAR(64) NULL, 
	user_agent NVARCHAR(300) NULL, 
	CONSTRAINT pk_audit_event PRIMARY KEY (id)
);
GO

CREATE INDEX ix_audit_event_actor ON lego.audit_event (actor, occurred_at);
GO

CREATE INDEX ix_audit_event_entity ON lego.audit_event (entity_type, entity_id, occurred_at);
GO

CREATE INDEX ix_audit_event_occurred_at ON lego.audit_event (occurred_at);
GO

-- --- category ---
CREATE TABLE lego.category (
	code VARCHAR(40) NOT NULL, 
	label NVARCHAR(120) NOT NULL, 
	description NVARCHAR(500) NULL, 
	sort_order INTEGER NOT NULL DEFAULT '0', 
	active BIT NOT NULL DEFAULT '1', 
	CONSTRAINT pk_category PRIMARY KEY (code)
);
GO

-- --- email_group ---
CREATE TABLE lego.email_group (
	id INTEGER NOT NULL IDENTITY, 
	group_key VARCHAR(80) NOT NULL, 
	name NVARCHAR(160) NOT NULL, 
	description NVARCHAR(500) NULL, 
	active BIT NOT NULL DEFAULT '1', 
	created_at DATETIME NOT NULL, 
	created_by NVARCHAR(128) NOT NULL, 
	updated_at DATETIME NOT NULL, 
	updated_by NVARCHAR(128) NOT NULL, 
	version INTEGER NOT NULL DEFAULT '1', 
	CONSTRAINT pk_email_group PRIMARY KEY (id), 
	CONSTRAINT uq_email_group_group_key UNIQUE (group_key)
);
GO

-- --- field_definition ---
CREATE TABLE lego.field_definition (
	id INTEGER NOT NULL IDENTITY, 
	entity VARCHAR(20) NOT NULL, 
	field_key VARCHAR(60) NOT NULL, 
	label NVARCHAR(120) NOT NULL, 
	help_text NVARCHAR(500) NULL, 
	data_type VARCHAR(20) NOT NULL, 
	required BIT NOT NULL DEFAULT '0', 
	default_value NTEXT NULL, 
	validation NTEXT NULL, 
	options NTEXT NULL, 
	categories NTEXT NULL, 
	sort_order INTEGER NOT NULL DEFAULT '0', 
	searchable BIT NOT NULL DEFAULT '0', 
	filterable BIT NOT NULL DEFAULT '0', 
	show_in_grid BIT NOT NULL DEFAULT '0', 
	active BIT NOT NULL DEFAULT '1', 
	created_at DATETIME NOT NULL, 
	created_by NVARCHAR(128) NOT NULL, 
	updated_at DATETIME NOT NULL, 
	updated_by NVARCHAR(128) NOT NULL, 
	version INTEGER NOT NULL DEFAULT '1', 
	CONSTRAINT pk_field_definition PRIMARY KEY (id), 
	CONSTRAINT uq_field_definition_entity_field_key UNIQUE (entity, field_key)
);
GO

-- --- import_batch ---
CREATE TABLE lego.import_batch (
	id INTEGER NOT NULL IDENTITY, 
	filename NVARCHAR(260) NOT NULL, 
	created_at DATETIME NOT NULL, 
	created_by NVARCHAR(128) NOT NULL, 
	duplicate_mode VARCHAR(20) NOT NULL, 
	total_rows INTEGER NOT NULL, 
	created_count INTEGER NOT NULL, 
	updated_count INTEGER NOT NULL, 
	skipped_count INTEGER NOT NULL, 
	failed_count INTEGER NOT NULL, 
	mapping NTEXT NULL, 
	errors NTEXT NULL, 
	CONSTRAINT pk_import_batch PRIMARY KEY (id)
);
GO

CREATE INDEX ix_import_batch_created_at ON lego.import_batch (created_at);
GO

-- --- inbox_item ---
CREATE TABLE lego.inbox_item (
	id BIGINT NOT NULL IDENTITY, 
	user_id NVARCHAR(128) NOT NULL, 
	kind VARCHAR(30) NOT NULL, 
	risk_id INTEGER NULL, 
	title NVARCHAR(300) NOT NULL, 
	body NVARCHAR(1000) NULL, 
	actor NVARCHAR(128) NULL, 
	created_at DATETIME NOT NULL, 
	read_at DATETIME NULL, 
	CONSTRAINT pk_inbox_item PRIMARY KEY (id)
);
GO

CREATE INDEX ix_inbox_item_user ON lego.inbox_item (user_id, read_at, created_at);
GO

-- --- initiative ---
CREATE TABLE lego.initiative (
	id INTEGER NOT NULL IDENTITY, 
	code VARCHAR(60) NOT NULL, 
	name NVARCHAR(160) NOT NULL, 
	note NVARCHAR(1000) NULL, 
	priority INTEGER NOT NULL DEFAULT '2', 
	target_date DATETIME NULL, 
	color VARCHAR(20) NOT NULL DEFAULT '#e60000', 
	active BIT NOT NULL DEFAULT '1', 
	sort_order INTEGER NOT NULL DEFAULT '0', 
	created_at DATETIME NOT NULL, 
	created_by NVARCHAR(128) NOT NULL, 
	updated_at DATETIME NOT NULL, 
	updated_by NVARCHAR(128) NOT NULL, 
	version INTEGER NOT NULL DEFAULT '1', 
	CONSTRAINT pk_initiative PRIMARY KEY (id), 
	CONSTRAINT uq_initiative_code UNIQUE (code)
);
GO

CREATE INDEX ix_initiative_priority ON lego.initiative (priority, sort_order);
GO

-- --- notification_rule ---
CREATE TABLE lego.notification_rule (
	id INTEGER NOT NULL IDENTITY, 
	rule_key VARCHAR(80) NOT NULL, 
	name NVARCHAR(160) NOT NULL, 
	kind VARCHAR(40) NOT NULL, 
	days INTEGER NULL, 
	min_days_overdue INTEGER NULL, 
	channels NTEXT NOT NULL DEFAULT '["email"]', 
	recipients NTEXT NOT NULL DEFAULT '["remediation_owner","risk_owner"]', 
	also_notify NTEXT NOT NULL DEFAULT '[]', 
	email_groups NTEXT NOT NULL DEFAULT '[]', 
	severities NTEXT NOT NULL DEFAULT '[]', 
	categories NTEXT NOT NULL DEFAULT '[]', 
	cooldown_days INTEGER NOT NULL DEFAULT '1', 
	sort_order INTEGER NOT NULL DEFAULT '0', 
	active BIT NOT NULL DEFAULT '1', 
	created_at DATETIME NOT NULL, 
	created_by NVARCHAR(128) NOT NULL, 
	updated_at DATETIME NOT NULL, 
	updated_by NVARCHAR(128) NOT NULL, 
	version INTEGER NOT NULL DEFAULT '1', 
	CONSTRAINT pk_notification_rule PRIMARY KEY (id), 
	CONSTRAINT uq_notification_rule_rule_key UNIQUE (rule_key)
);
GO

-- --- notification_setting ---
CREATE TABLE lego.notification_setting (
	id INTEGER NOT NULL IDENTITY, 
	enabled BIT NOT NULL DEFAULT '0', 
	base_url NVARCHAR(300) NOT NULL DEFAULT 'http://localhost:5180', 
	email_enabled BIT NOT NULL DEFAULT '0', 
	sendmail_path NVARCHAR(300) NOT NULL DEFAULT '/usr/sbin/sendmail', 
	from_address NVARCHAR(200) NULL, 
	smtp_host NVARCHAR(200) NULL, 
	smtp_port INTEGER NOT NULL DEFAULT '587', 
	smtp_user NVARCHAR(200) NULL, 
	smtp_password NVARCHAR(500) NULL, 
	smtp_use_tls BIT NOT NULL DEFAULT '1', 
	teams_enabled BIT NOT NULL DEFAULT '0', 
	teams_webhook_url NVARCHAR(1000) NULL, 
	created_at DATETIME NOT NULL, 
	created_by NVARCHAR(128) NOT NULL, 
	updated_at DATETIME NOT NULL, 
	updated_by NVARCHAR(128) NOT NULL, 
	version INTEGER NOT NULL DEFAULT '1', 
	CONSTRAINT pk_notification_setting PRIMARY KEY (id)
);
GO

-- --- report_template ---
CREATE TABLE lego.report_template (
	id INTEGER NOT NULL IDENTITY, 
	template_key VARCHAR(80) NOT NULL, 
	name NVARCHAR(160) NOT NULL, 
	description NVARCHAR(500) NULL, 
	definition NTEXT NOT NULL, 
	sort_order INTEGER NOT NULL DEFAULT '0', 
	active BIT NOT NULL DEFAULT '1', 
	system BIT NOT NULL DEFAULT '0', 
	created_at DATETIME NOT NULL, 
	created_by NVARCHAR(128) NOT NULL, 
	updated_at DATETIME NOT NULL, 
	updated_by NVARCHAR(128) NOT NULL, 
	version INTEGER NOT NULL DEFAULT '1', 
	CONSTRAINT pk_report_template PRIMARY KEY (id), 
	CONSTRAINT uq_report_template_template_key UNIQUE (template_key)
);
GO

-- --- risk_approval ---
CREATE TABLE lego.risk_approval (
	id INTEGER NOT NULL IDENTITY, 
	risk_id INTEGER NOT NULL, 
	from_status VARCHAR(40) NOT NULL, 
	to_status VARCHAR(40) NOT NULL, 
	status VARCHAR(20) NOT NULL DEFAULT 'pending', 
	requested_by NVARCHAR(128) NOT NULL, 
	requested_at DATETIME NOT NULL, 
	approver NVARCHAR(128) NOT NULL, 
	reason NVARCHAR(1000) NULL, 
	evidence NTEXT NULL, 
	expires_on DATETIME NULL, 
	decided_by NVARCHAR(128) NULL, 
	decided_at DATETIME NULL, 
	decision_note NVARCHAR(1000) NULL, 
	CONSTRAINT pk_risk_approval PRIMARY KEY (id)
);
GO

CREATE INDEX ix_risk_approval_pending ON lego.risk_approval (status, approver);
GO

CREATE INDEX ix_risk_approval_risk ON lego.risk_approval (risk_id);
GO

-- --- risk_follow ---
CREATE TABLE lego.risk_follow (
	risk_id INTEGER NOT NULL, 
	user_id NVARCHAR(128) NOT NULL, 
	created_at DATETIME NOT NULL, 
	CONSTRAINT pk_risk_follow PRIMARY KEY (risk_id, user_id)
);
GO

CREATE INDEX ix_risk_follow_user ON lego.risk_follow (user_id);
GO

-- --- risk_snapshot ---
CREATE TABLE lego.risk_snapshot (
	snapshot_date DATETIME NOT NULL, 
	risk_id INTEGER NOT NULL, 
	status_code VARCHAR(40) NOT NULL, 
	severity_code VARCHAR(40) NOT NULL, 
	category_code VARCHAR(40) NOT NULL, 
	is_open BIT NOT NULL, 
	is_overdue BIT NOT NULL, 
	due_date DATETIME NULL, 
	CONSTRAINT pk_risk_snapshot PRIMARY KEY (snapshot_date, risk_id)
);
GO

CREATE INDEX ix_risk_snapshot_date ON lego.risk_snapshot (snapshot_date);
GO

-- --- role_permission ---
CREATE TABLE lego.role_permission (
	role VARCHAR(20) NOT NULL, 
	permission VARCHAR(60) NOT NULL, 
	CONSTRAINT pk_role_permission PRIMARY KEY (role, permission)
);
GO

-- --- saved_view ---
CREATE TABLE lego.saved_view (
	id INTEGER NOT NULL IDENTITY, 
	owner NVARCHAR(128) NOT NULL, 
	surface VARCHAR(40) NOT NULL DEFAULT 'risks', 
	name NVARCHAR(120) NOT NULL, 
	definition NTEXT NOT NULL, 
	shared BIT NOT NULL DEFAULT '0', 
	created_at DATETIME NOT NULL, 
	CONSTRAINT pk_saved_view PRIMARY KEY (id), 
	CONSTRAINT uq_saved_view_owner_surface_name UNIQUE (owner, surface, name)
);
GO

-- --- severity ---
CREATE TABLE lego.severity (
	code VARCHAR(40) NOT NULL, 
	label NVARCHAR(120) NOT NULL, 
	rank INTEGER NOT NULL, 
	color VARCHAR(20) NOT NULL DEFAULT '#94a3b8', 
	sla_days INTEGER NULL, 
	active BIT NOT NULL DEFAULT '1', 
	CONSTRAINT pk_severity PRIMARY KEY (code)
);
GO

-- --- status ---
CREATE TABLE lego.status (
	code VARCHAR(40) NOT NULL, 
	label NVARCHAR(120) NOT NULL, 
	description NVARCHAR(500) NULL, 
	is_open BIT NOT NULL DEFAULT '1', 
	is_closed BIT NOT NULL DEFAULT '0', 
	is_initial BIT NOT NULL DEFAULT '0', 
	color VARCHAR(20) NOT NULL DEFAULT '#94a3b8', 
	sort_order INTEGER NOT NULL DEFAULT '0', 
	active BIT NOT NULL DEFAULT '1', 
	CONSTRAINT pk_status PRIMARY KEY (code)
);
GO

-- --- tag ---
CREATE TABLE lego.tag (
	id INTEGER NOT NULL IDENTITY, 
	code VARCHAR(60) NOT NULL, 
	label NVARCHAR(120) NOT NULL, 
	color VARCHAR(20) NOT NULL DEFAULT '#a78bfa', 
	description NVARCHAR(500) NULL, 
	active BIT NOT NULL DEFAULT '1', 
	CONSTRAINT pk_tag PRIMARY KEY (id), 
	CONSTRAINT uq_tag_code UNIQUE (code)
);
GO

-- --- team ---
CREATE TABLE lego.team (
	id INTEGER NOT NULL IDENTITY, 
	code VARCHAR(60) NOT NULL, 
	name NVARCHAR(160) NOT NULL, 
	description NVARCHAR(500) NULL, 
	email NVARCHAR(256) NULL, 
	color VARCHAR(20) NULL, 
	active BIT NOT NULL DEFAULT '1', 
	created_at DATETIME NOT NULL, 
	created_by NVARCHAR(128) NOT NULL, 
	updated_at DATETIME NOT NULL, 
	updated_by NVARCHAR(128) NOT NULL, 
	version INTEGER NOT NULL DEFAULT '1', 
	CONSTRAINT pk_team PRIMARY KEY (id), 
	CONSTRAINT uq_team_code UNIQUE (code)
);
GO

-- --- value_list ---
CREATE TABLE lego.value_list (
	list_key VARCHAR(60) NOT NULL, 
	label NVARCHAR(120) NOT NULL, 
	description NVARCHAR(500) NULL, 
	strict BIT NOT NULL DEFAULT '0', 
	system BIT NOT NULL DEFAULT '0', 
	CONSTRAINT pk_value_list PRIMARY KEY (list_key)
);
GO

-- --- application_access ---
CREATE TABLE lego.application_access (
	application_id INTEGER NOT NULL, 
	user_id NVARCHAR(128) NOT NULL, 
	access VARCHAR(20) NOT NULL DEFAULT 'read', 
	CONSTRAINT pk_application_access PRIMARY KEY (application_id, user_id), 
	CONSTRAINT fk_application_access_application_id_application FOREIGN KEY(application_id) REFERENCES lego.application (id)
);
GO

-- --- email_group_member ---
CREATE TABLE lego.email_group_member (
	id INTEGER NOT NULL IDENTITY, 
	group_id INTEGER NOT NULL, 
	kind VARCHAR(20) NOT NULL, 
	user_id NVARCHAR(128) NULL, 
	email NVARCHAR(256) NULL, 
	created_at DATETIME NOT NULL, 
	created_by NVARCHAR(128) NOT NULL, 
	CONSTRAINT pk_email_group_member PRIMARY KEY (id), 
	CONSTRAINT fk_email_group_member_group_id_email_group FOREIGN KEY(group_id) REFERENCES lego.email_group (id)
);
GO

CREATE INDEX ix_email_group_member_email ON lego.email_group_member (group_id, email);
GO

CREATE INDEX ix_email_group_member_group ON lego.email_group_member (group_id);
GO

CREATE INDEX ix_email_group_member_user ON lego.email_group_member (group_id, user_id);
GO

-- --- report_schedule ---
CREATE TABLE lego.report_schedule (
	id INTEGER NOT NULL IDENTITY, 
	template_id INTEGER NOT NULL, 
	name NVARCHAR(160) NOT NULL, 
	cadence VARCHAR(20) NOT NULL DEFAULT 'daily', 
	weekday INTEGER NULL, 
	hour_local INTEGER NOT NULL DEFAULT '8', 
	email_groups NTEXT NOT NULL DEFAULT '[]', 
	enabled BIT NOT NULL DEFAULT '1', 
	last_run_at DATETIME NULL, 
	last_status VARCHAR(40) NULL, 
	created_at DATETIME NOT NULL, 
	created_by NVARCHAR(128) NOT NULL, 
	updated_at DATETIME NOT NULL, 
	updated_by NVARCHAR(128) NOT NULL, 
	version INTEGER NOT NULL DEFAULT '1', 
	CONSTRAINT pk_report_schedule PRIMARY KEY (id), 
	CONSTRAINT fk_report_schedule_template_id_report_template FOREIGN KEY(template_id) REFERENCES lego.report_template (id)
);
GO

CREATE INDEX ix_report_schedule_template ON lego.report_schedule (template_id);
GO

-- --- risk ---
CREATE TABLE lego.risk (
	id INTEGER NOT NULL IDENTITY, 
	risk_key VARCHAR(20) NULL, 
	title NVARCHAR(300) NOT NULL, 
	description NTEXT NULL, 
	category_code VARCHAR(40) NOT NULL, 
	severity_code VARCHAR(40) NOT NULL, 
	status_code VARCHAR(40) NOT NULL, 
	risk_owner NVARCHAR(128) NULL, 
	remediation_owner NVARCHAR(128) NULL, 
	remediation_plan NTEXT NULL, 
	due_date DATETIME NULL, 
	source_ref NVARCHAR(300) NULL, 
	closed_at DATETIME NULL, 
	attributes NTEXT NOT NULL DEFAULT '{}', 
	search_text NVARCHAR(1000) COLLATE Latin1_General_BIN2 NULL, 
	assigned_team_id INTEGER NULL, 
	likelihood INTEGER NULL, 
	impact INTEGER NULL, 
	inherent_score INTEGER NULL, 
	residual_likelihood INTEGER NULL, 
	residual_impact INTEGER NULL, 
	residual_score INTEGER NULL, 
	accepted_until DATETIME NULL, 
	archived_at DATETIME NULL, 
	archived_by NVARCHAR(128) NULL, 
	created_at DATETIME NOT NULL, 
	created_by NVARCHAR(128) NOT NULL, 
	updated_at DATETIME NOT NULL, 
	updated_by NVARCHAR(128) NOT NULL, 
	version INTEGER NOT NULL DEFAULT '1', 
	CONSTRAINT pk_risk PRIMARY KEY (id), 
	CONSTRAINT uq_risk_risk_key UNIQUE (risk_key), 
	CONSTRAINT fk_risk_category_code_category FOREIGN KEY(category_code) REFERENCES lego.category (code), 
	CONSTRAINT fk_risk_severity_code_severity FOREIGN KEY(severity_code) REFERENCES lego.severity (code), 
	CONSTRAINT fk_risk_status_code_status FOREIGN KEY(status_code) REFERENCES lego.status (code)
);
GO

CREATE INDEX ix_risk_accepted_until ON lego.risk (accepted_until);
GO

CREATE INDEX ix_risk_archived_at ON lego.risk (archived_at);
GO

CREATE INDEX ix_risk_assigned_team ON lego.risk (assigned_team_id);
GO

CREATE INDEX ix_risk_category ON lego.risk (category_code);
GO

CREATE INDEX ix_risk_inherent_score ON lego.risk (inherent_score);
GO

CREATE INDEX ix_risk_remediation_owner ON lego.risk (remediation_owner);
GO

CREATE INDEX ix_risk_risk_owner ON lego.risk (risk_owner);
GO

CREATE INDEX ix_risk_severity ON lego.risk (severity_code);
GO

CREATE INDEX ix_risk_status_due ON lego.risk (status_code, due_date);
GO

CREATE INDEX ix_risk_updated_at ON lego.risk (updated_at);
GO

-- --- status_transition ---
CREATE TABLE lego.status_transition (
	id INTEGER NOT NULL IDENTITY, 
	from_status VARCHAR(40) NOT NULL, 
	to_status VARCHAR(40) NOT NULL, 
	label NVARCHAR(120) NULL, 
	permission VARCHAR(60) NULL, 
	requires_reason BIT NOT NULL DEFAULT '0', 
	requires_evidence BIT NOT NULL DEFAULT '0', 
	requires_approval BIT NOT NULL DEFAULT '0', 
	requires_expiry BIT NOT NULL DEFAULT '0', 
	CONSTRAINT pk_status_transition PRIMARY KEY (id), 
	CONSTRAINT uq_status_transition_from_status_to_status UNIQUE (from_status, to_status), 
	CONSTRAINT fk_status_transition_from_status_status FOREIGN KEY(from_status) REFERENCES lego.status (code), 
	CONSTRAINT fk_status_transition_to_status_status FOREIGN KEY(to_status) REFERENCES lego.status (code)
);
GO

-- --- team_member ---
CREATE TABLE lego.team_member (
	team_id INTEGER NOT NULL, 
	user_id NVARCHAR(128) NOT NULL, 
	role VARCHAR(20) NOT NULL DEFAULT 'member', 
	added_at DATETIME NOT NULL, 
	added_by NVARCHAR(128) NOT NULL, 
	CONSTRAINT pk_team_member PRIMARY KEY (team_id, user_id), 
	CONSTRAINT fk_team_member_team_id_team FOREIGN KEY(team_id) REFERENCES lego.team (id)
);
GO

CREATE INDEX ix_team_member_user ON lego.team_member (user_id);
GO

-- --- value_list_item ---
CREATE TABLE lego.value_list_item (
	id INTEGER NOT NULL IDENTITY, 
	list_key VARCHAR(60) NOT NULL, 
	value NVARCHAR(120) NOT NULL, 
	label NVARCHAR(120) NOT NULL, 
	color VARCHAR(20) NULL, 
	sort_order INTEGER NOT NULL DEFAULT '0', 
	active BIT NOT NULL DEFAULT '1', 
	CONSTRAINT pk_value_list_item PRIMARY KEY (id), 
	CONSTRAINT uq_value_list_item_list_key_value UNIQUE (list_key, value), 
	CONSTRAINT fk_value_list_item_list_key_value_list FOREIGN KEY(list_key) REFERENCES lego.value_list (list_key)
);
GO

CREATE INDEX ix_value_list_item_list ON lego.value_list_item (list_key, sort_order);
GO

-- --- notification_delivery ---
CREATE TABLE lego.notification_delivery (
	id INTEGER NOT NULL IDENTITY, 
	rule_key VARCHAR(80) NOT NULL, 
	risk_id INTEGER NOT NULL, 
	recipient NVARCHAR(256) NOT NULL, 
	channel VARCHAR(20) NOT NULL, 
	sent_at DATETIME NOT NULL, 
	status VARCHAR(20) NOT NULL, 
	detail NVARCHAR(1000) NULL, 
	correlation_id VARCHAR(64) NULL, 
	CONSTRAINT pk_notification_delivery PRIMARY KEY (id), 
	CONSTRAINT fk_notification_delivery_risk_id_risk FOREIGN KEY(risk_id) REFERENCES lego.risk (id)
);
GO

CREATE INDEX ix_notification_delivery_lookup ON lego.notification_delivery (rule_key, risk_id, recipient, channel, sent_at);
GO

CREATE INDEX ix_notification_delivery_sent_at ON lego.notification_delivery (sent_at);
GO

-- --- report_run ---
CREATE TABLE lego.report_run (
	id INTEGER NOT NULL IDENTITY, 
	template_id INTEGER NOT NULL, 
	schedule_id INTEGER NULL, 
	triggered_by NVARCHAR(128) NOT NULL, 
	kind VARCHAR(20) NOT NULL, 
	recipient_count INTEGER NOT NULL DEFAULT '0', 
	row_count INTEGER NOT NULL DEFAULT '0', 
	status VARCHAR(20) NOT NULL, 
	detail NVARCHAR(1000) NULL, 
	ran_at DATETIME NOT NULL, 
	correlation_id VARCHAR(64) NULL, 
	CONSTRAINT pk_report_run PRIMARY KEY (id), 
	CONSTRAINT fk_report_run_template_id_report_template FOREIGN KEY(template_id) REFERENCES lego.report_template (id), 
	CONSTRAINT fk_report_run_schedule_id_report_schedule FOREIGN KEY(schedule_id) REFERENCES lego.report_schedule (id)
);
GO

CREATE INDEX ix_report_run_ran_at ON lego.report_run (ran_at);
GO

-- --- risk_application ---
CREATE TABLE lego.risk_application (
	risk_id INTEGER NOT NULL, 
	application_id INTEGER NOT NULL, 
	is_primary BIT NOT NULL DEFAULT '0', 
	CONSTRAINT pk_risk_application PRIMARY KEY (risk_id, application_id), 
	CONSTRAINT fk_risk_application_risk_id_risk FOREIGN KEY(risk_id) REFERENCES lego.risk (id), 
	CONSTRAINT fk_risk_application_application_id_application FOREIGN KEY(application_id) REFERENCES lego.application (id)
);
GO

CREATE INDEX ix_risk_application_app ON lego.risk_application (application_id);
GO

-- --- risk_comment ---
CREATE TABLE lego.risk_comment (
	id INTEGER NOT NULL IDENTITY, 
	risk_id INTEGER NOT NULL, 
	body NTEXT NOT NULL, 
	kind VARCHAR(20) NOT NULL DEFAULT 'comment', 
	created_at DATETIME NOT NULL, 
	created_by NVARCHAR(128) NOT NULL, 
	CONSTRAINT pk_risk_comment PRIMARY KEY (id), 
	CONSTRAINT fk_risk_comment_risk_id_risk FOREIGN KEY(risk_id) REFERENCES lego.risk (id)
);
GO

CREATE INDEX ix_risk_comment_risk ON lego.risk_comment (risk_id);
GO

-- --- risk_evidence ---
CREATE TABLE lego.risk_evidence (
	id INTEGER NOT NULL IDENTITY, 
	risk_id INTEGER NOT NULL, 
	kind VARCHAR(20) NOT NULL, 
	label NVARCHAR(200) NOT NULL, 
	url NVARCHAR(2000) NULL, 
	file_name NVARCHAR(260) NULL, 
	content_type VARCHAR(120) NULL, 
	size_bytes INTEGER NULL, 
	storage_key NVARCHAR(500) NULL, 
	created_at DATETIME NOT NULL, 
	created_by NVARCHAR(128) NOT NULL, 
	CONSTRAINT pk_risk_evidence PRIMARY KEY (id), 
	CONSTRAINT fk_risk_evidence_risk_id_risk FOREIGN KEY(risk_id) REFERENCES lego.risk (id)
);
GO

CREATE INDEX ix_risk_evidence_risk ON lego.risk_evidence (risk_id);
GO

-- --- risk_initiative ---
CREATE TABLE lego.risk_initiative (
	risk_id INTEGER NOT NULL, 
	initiative_id INTEGER NOT NULL, 
	CONSTRAINT pk_risk_initiative PRIMARY KEY (risk_id, initiative_id), 
	CONSTRAINT fk_risk_initiative_risk_id_risk FOREIGN KEY(risk_id) REFERENCES lego.risk (id), 
	CONSTRAINT fk_risk_initiative_initiative_id_initiative FOREIGN KEY(initiative_id) REFERENCES lego.initiative (id)
);
GO

CREATE INDEX ix_risk_initiative_initiative ON lego.risk_initiative (initiative_id);
GO

-- --- risk_tag ---
CREATE TABLE lego.risk_tag (
	risk_id INTEGER NOT NULL, 
	tag_id INTEGER NOT NULL, 
	CONSTRAINT pk_risk_tag PRIMARY KEY (risk_id, tag_id), 
	CONSTRAINT fk_risk_tag_risk_id_risk FOREIGN KEY(risk_id) REFERENCES lego.risk (id), 
	CONSTRAINT fk_risk_tag_tag_id_tag FOREIGN KEY(tag_id) REFERENCES lego.tag (id)
);
GO

CREATE INDEX ix_risk_tag_tag ON lego.risk_tag (tag_id);
GO

-- --- alembic_version (stamp 0016) ---
IF OBJECT_ID(N'[lego].[alembic_version]', N'U') IS NULL
BEGIN
  CREATE TABLE [lego].[alembic_version] (
    version_num VARCHAR(32) NOT NULL,
    CONSTRAINT pk_alembic_version PRIMARY KEY (version_num)
  );
END;
GO

DELETE FROM [lego].[alembic_version];
INSERT INTO [lego].[alembic_version] (version_num) VALUES (N'0016');
GO

PRINT N'Lego schema applied.';
GO
