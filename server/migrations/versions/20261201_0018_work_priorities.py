"""SWCI leads, crew, prioritised work, updates and reminders

Self-contained on purpose: no imports from app.db, so later table changes
can't break this step on a new database.

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-01
"""
from alembic import op
import sqlalchemy as sa

revision = '0018'
down_revision = '0017'
branch_labels = None
depends_on = None


def _schema():
    if op.get_bind().dialect.name != 'mssql':
        return None
    from app.core.settings import get_settings
    return get_settings().database.schema_name or 'lego'


def upgrade() -> None:
    sch = _schema()
    for col in (sa.Column('crew', sa.Unicode(length=120), nullable=True), sa.Column('email_group_id', sa.Integer(), nullable=True)):
        op.add_column('application', col, schema=sch)
    op.create_table(
        'swci_lead',
        sa.Column('application_id', sa.Integer(), autoincrement=False, nullable=False),
        sa.Column('user_id', sa.Unicode(length=128), nullable=False),
        sa.Column('added_at', sa.DateTime(), nullable=False),
        sa.Column('added_by', sa.Unicode(length=128), nullable=False),
        sa.PrimaryKeyConstraint('application_id', 'user_id', name='pk_swci_lead'),
        schema=sch)
    op.create_index('ix_swci_lead_user', 'swci_lead', ['user_id'], schema=sch)
    op.create_table(
        'work_priority',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('application_id', sa.Integer(), nullable=False),
        sa.Column('kind', sa.String(length=10), nullable=False),
        sa.Column('ref_id', sa.Integer(), nullable=False),
        sa.Column('label', sa.Unicode(length=200), nullable=False),
        sa.Column('title', sa.Unicode(length=300), nullable=False),
        sa.Column('rank', sa.Integer(), nullable=False),
        sa.Column('due_date', sa.Date(), nullable=False),
        sa.Column('note', sa.Unicode(length=1000), nullable=True),
        sa.Column('state', sa.String(length=12), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('assigned_by', sa.Unicode(length=128), nullable=False),
        sa.Column('assigned_at', sa.DateTime(), nullable=False),
        sa.Column('status_by', sa.Unicode(length=128), nullable=True),
        sa.Column('status_at', sa.DateTime(), nullable=True),
        sa.Column('signed_by', sa.Unicode(length=128), nullable=True),
        sa.Column('signed_at', sa.DateTime(), nullable=True),
        sa.Column('version', sa.Integer(), server_default='1', nullable=False),
        sa.PrimaryKeyConstraint('id', name='pk_work_priority'),
        schema=sch)
    op.create_index('ix_work_priority_app', 'work_priority', ['application_id', 'state'], schema=sch)
    op.create_index('ix_work_priority_due', 'work_priority', ['state', 'due_date'], schema=sch)
    op.create_index('uq_work_priority_open', 'work_priority', ['application_id', 'kind', 'ref_id'], unique=True, schema=sch,
                    mssql_where=sa.text("state = 'open'"), sqlite_where=sa.text("state = 'open'"))
    op.create_table(
        'work_update',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('priority_id', sa.Integer(), nullable=False),
        sa.Column('at', sa.DateTime(), nullable=False),
        sa.Column('actor', sa.Unicode(length=128), nullable=False),
        sa.Column('action', sa.String(length=20), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=True),
        sa.Column('comment', sa.Unicode(length=2000), nullable=True),
        sa.PrimaryKeyConstraint('id', name='pk_work_update'),
        schema=sch)
    op.create_index('ix_work_update_priority', 'work_update', ['priority_id'], schema=sch)
    op.create_table(
        'work_reminder',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('priority_id', sa.Integer(), nullable=False),
        sa.Column('reason', sa.String(length=60), nullable=False),
        sa.Column('recipient', sa.Unicode(length=256), nullable=False),
        sa.Column('status', sa.String(length=12), nullable=False),
        sa.Column('attempts', sa.Integer(), server_default='1', nullable=False),
        sa.Column('at', sa.DateTime(), nullable=False),
        sa.Column('detail', sa.Unicode(length=500), nullable=True),
        sa.PrimaryKeyConstraint('id', name='pk_work_reminder'),
        sa.UniqueConstraint('priority_id', 'reason', 'recipient', name='uq_work_reminder_claim'),
        schema=sch)
    vl = sa.table('value_list', sa.column('list_key', sa.String), sa.column('label', sa.Unicode), sa.column('description', sa.Unicode),
                  sa.column('strict', sa.Boolean), sa.column('system', sa.Boolean), schema=sch)
    if not op.get_bind().execute(sa.select(vl.c.list_key).where(vl.c.list_key == 'crew')).first():
        op.execute(vl.insert().values(list_key='crew', label='Crew', description='Crews that own groups of applications',
                                      strict=False, system=True))


def downgrade() -> None:
    sch = _schema()
    for t in ('work_reminder', 'work_update', 'work_priority', 'swci_lead'):
        op.drop_table(t, schema=sch)
    if sch:
        op.drop_column('application', 'email_group_id', schema=sch)
        op.drop_column('application', 'crew', schema=sch)
    else:
        with op.batch_alter_table('application') as b:
            b.drop_column('email_group_id')
            b.drop_column('crew')
