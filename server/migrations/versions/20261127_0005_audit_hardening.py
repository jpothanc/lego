"""audit: client context, search indexes, immutability (SQL Server)

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-27
"""
from alembic import op
import sqlalchemy as sa

revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def _schema():
    # ALTER TABLE ADD COLUMN is not covered by schema_translate_map, so pass
    # the schema explicitly on SQL Server (SQLite has no schemas).
    if op.get_bind().dialect.name != 'mssql':
        return None
    from app.core.settings import get_settings
    return get_settings().database.schema_name or 'lego'


def upgrade() -> None:
    sch = _schema()
    if sch:
        op.add_column('audit_event', sa.Column('client_ip', sa.String(length=64), nullable=True), schema=sch)
        op.add_column('audit_event', sa.Column('user_agent', sa.Unicode(length=300), nullable=True), schema=sch)
    else:
        with op.batch_alter_table('audit_event') as b:
            b.add_column(sa.Column('client_ip', sa.String(length=64), nullable=True))
            b.add_column(sa.Column('user_agent', sa.Unicode(length=300), nullable=True))
    op.create_index('ix_audit_event_occurred_at', 'audit_event', ['occurred_at'], unique=False, schema=sch)
    op.create_index('ix_audit_event_actor', 'audit_event', ['actor', 'occurred_at'], unique=False, schema=sch)

    if sch:
        schema = sch
        # Audit rows are append-only for everyone, including db_owner sessions
        # going through the app. Changing history requires dropping this
        # trigger, which is itself a visible, privileged DDL action.
        op.execute(f"""
CREATE OR ALTER TRIGGER [{schema}].[trg_audit_event_immutable]
ON [{schema}].[audit_event]
INSTEAD OF UPDATE, DELETE
AS
BEGIN
    SET NOCOUNT ON;
    THROW 51000, 'Audit history is append-only: audit_event rows cannot be updated or deleted.', 1;
END
""")


def downgrade() -> None:
    sch = _schema()
    if sch:
        op.execute(f"DROP TRIGGER IF EXISTS [{sch}].[trg_audit_event_immutable]")
    op.drop_index('ix_audit_event_actor', table_name='audit_event', schema=sch)
    op.drop_index('ix_audit_event_occurred_at', table_name='audit_event', schema=sch)
    if sch:
        op.drop_column('audit_event', 'user_agent', schema=sch)
        op.drop_column('audit_event', 'client_ip', schema=sch)
    else:
        with op.batch_alter_table('audit_event') as b:
            b.drop_column('user_agent')
            b.drop_column('client_ip')
