"""Reports to audiences: a schedule goes to crew leads, risk leads, stream leads, risk team and/or SWCI leads (each person
only their own rows) and can be limited to streams. Replaces 0035's crew_leads switch with audiences.

Revision ID: 0036
Revises: 0035
Create Date: 2026-12-06
"""
from alembic import op
import sqlalchemy as sa

revision = '0036'
down_revision = '0035'
branch_labels = None
depends_on = None


def _schema():
    if op.get_bind().dialect.name != 'mssql':
        return None
    from app.core.settings import get_settings
    return get_settings().database.schema_name or 'lego'


def _table(schema):
    return sa.table('report_schedule', sa.column('crew_leads', sa.Boolean()), sa.column('audiences', sa.UnicodeText()), schema=schema)


def upgrade() -> None:
    s = _schema()
    with op.batch_alter_table('report_schedule', schema=s) as b:
        b.add_column(sa.Column('audiences', sa.UnicodeText(), nullable=False, server_default='[]'))
        b.add_column(sa.Column('streams', sa.UnicodeText(), nullable=False, server_default='[]'))
    t = _table(s)
    op.execute(t.update().where(t.c.crew_leads == sa.true()).values(audiences='["crew_leads"]'))
    if op.get_bind().dialect.name == 'mssql':
        op.drop_column('report_schedule', 'crew_leads', schema=s, mssql_drop_default=True)
    else:
        with op.batch_alter_table('report_schedule', schema=s) as b:
            b.drop_column('crew_leads')


def downgrade() -> None:
    s = _schema()
    with op.batch_alter_table('report_schedule', schema=s) as b:
        b.add_column(sa.Column('crew_leads', sa.Boolean(), nullable=False, server_default='0'))
    t = _table(s)
    op.execute(t.update().where(t.c.audiences.like('%crew_leads%')).values(crew_leads=True))
    if op.get_bind().dialect.name == 'mssql':
        op.drop_column('report_schedule', 'streams', schema=s, mssql_drop_default=True)
        op.drop_column('report_schedule', 'audiences', schema=s, mssql_drop_default=True)
    else:
        with op.batch_alter_table('report_schedule', schema=s) as b:
            b.drop_column('streams')
            b.drop_column('audiences')
