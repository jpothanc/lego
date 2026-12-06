"""Reports more than once: a schedule runs on several days and at several times; and skips sending when there is
nothing to report (on by default).

Revision ID: 0037
Revises: 0036
Create Date: 2026-12-06
"""
from alembic import op
import sqlalchemy as sa

revision = '0037'
down_revision = '0036'
branch_labels = None
depends_on = None


def _schema():
    if op.get_bind().dialect.name != 'mssql':
        return None
    from app.core.settings import get_settings
    return get_settings().database.schema_name or 'lego'


def upgrade() -> None:
    s = _schema()
    with op.batch_alter_table('report_schedule', schema=s) as b:
        b.add_column(sa.Column('days', sa.UnicodeText(), nullable=False, server_default='[]'))
        b.add_column(sa.Column('hours', sa.UnicodeText(), nullable=False, server_default='[]'))
        b.add_column(sa.Column('skip_empty', sa.Boolean(), nullable=False, server_default='1'))
    # What each schedule had: its one day and one time.
    t = sa.table('report_schedule', sa.column('id', sa.Integer()), sa.column('cadence', sa.String()), sa.column('weekday', sa.Integer()),
                 sa.column('hour_local', sa.Integer()), sa.column('days', sa.UnicodeText()), sa.column('hours', sa.UnicodeText()), schema=s)
    bind = op.get_bind()
    for sid, cadence, weekday, hour in bind.execute(sa.select(t.c.id, t.c.cadence, t.c.weekday, t.c.hour_local)).all():
        days = '[%d]' % weekday if weekday is not None and cadence != 'daily' else '[]'
        bind.execute(t.update().where(t.c.id == sid).values(days=days, hours='[%d]' % (hour if hour is not None else 8)))


def downgrade() -> None:
    s = _schema()
    if op.get_bind().dialect.name == 'mssql':
        for c in ('skip_empty', 'hours', 'days'):
            op.drop_column('report_schedule', c, schema=s, mssql_drop_default=True)
    else:
        with op.batch_alter_table('report_schedule', schema=s) as b:
            for c in ('skip_empty', 'hours', 'days'):
                b.drop_column(c)
