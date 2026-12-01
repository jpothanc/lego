"""Automatic emails: switches, reminder timing, and the queue / log of every email

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-01
"""
from alembic import op
import sqlalchemy as sa

revision = '0026'
down_revision = '0025'
branch_labels = None
depends_on = None

FLAGS = ('mail_initiative', 'mail_work', 'mail_reminders')
DAYS = (('remind_before', '5'), ('remind_every', '1'), ('remind_late_every', '1'))


def _schema():
    if op.get_bind().dialect.name != 'mssql':
        return None
    from app.core.settings import get_settings
    return get_settings().database.schema_name or 'lego'


def upgrade() -> None:
    sch = _schema()
    for c in FLAGS:
        op.add_column('notification_setting', sa.Column(c, sa.Boolean(), nullable=False, server_default='1'), schema=sch)
    for c, d in DAYS:
        op.add_column('notification_setting', sa.Column(c, sa.Integer(), nullable=False, server_default=d), schema=sch)
    op.create_table(
        'mail_queue',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('kind', sa.String(20), nullable=False),
        sa.Column('recipient', sa.Unicode(256), nullable=False),
        sa.Column('refs', sa.UnicodeText(), nullable=False),
        sa.Column('subject', sa.Unicode(300)),
        sa.Column('status', sa.String(12), nullable=False),
        sa.Column('attempts', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('actor', sa.Unicode(128), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('at', sa.DateTime(), nullable=False),
        sa.Column('detail', sa.Unicode(500)), schema=sch)
    op.create_index('ix_mail_queue_status', 'mail_queue', ['status', 'at'], schema=sch)
    # Email used to need both switches. Where only one was on, nothing was sent: keep it that way.
    ns = sa.table('notification_setting', *[sa.column(c, sa.Boolean) for c in ('enabled', 'email_enabled') + FLAGS], schema=sch)
    op.get_bind().execute(ns.update().where(ns.c.enabled == sa.false(), ns.c.email_enabled == sa.true()).values({c: False for c in FLAGS}))


def downgrade() -> None:
    sch = _schema()
    op.drop_table('mail_queue', schema=sch)
    for c in [d[0] for d in DAYS][::-1] + list(FLAGS)[::-1]:
        op.drop_column('notification_setting', c, schema=sch, mssql_drop_default=True)
