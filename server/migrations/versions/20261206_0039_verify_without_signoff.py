"""Initiative rows a SWCI lead reports finished go straight to the Risk team's Verify queue (no separate sign-off).
work_priority.reported_status keeps what they reported; rows waiting for sign-off now move to Verify.

Revision ID: 0039
Revises: 0038
Create Date: 2026-12-06
"""
from alembic import op
import sqlalchemy as sa

revision = '0039'
down_revision = '0038'
branch_labels = None
depends_on = None


def _schema():
    if op.get_bind().dialect.name != 'mssql':
        return None
    from app.core.settings import get_settings
    return get_settings().database.schema_name or 'lego'


def _wp(s):
    return sa.table('work_priority', sa.column('kind', sa.String()), sa.column('state', sa.String()), sa.column('status', sa.String()),
                    sa.column('reported_status', sa.String()), schema=s)


def upgrade() -> None:
    s = _schema()
    if op.get_bind().dialect.name == 'mssql':
        op.add_column('work_priority', sa.Column('reported_status', sa.String(20), nullable=True), schema=s)
    else:
        with op.batch_alter_table('work_priority') as b:
            b.add_column(sa.Column('reported_status', sa.String(20), nullable=True))
    t = _wp(s)
    for st in ('completed', 'affirmed', 'closed'):
        op.execute(t.update().where(t.c.kind == 'item', t.c.state == 'open', t.c.status == st).values(status='verify', reported_status=st))


def downgrade() -> None:
    s = _schema()
    t = _wp(s)
    for st in ('completed', 'affirmed', 'closed'):
        op.execute(t.update().where(t.c.state == 'open', t.c.status == 'verify', t.c.reported_status == st).values(status=st))
    if op.get_bind().dialect.name == 'mssql':
        op.drop_column('work_priority', 'reported_status', schema=s)
    else:
        with op.batch_alter_table('work_priority') as b:
            b.drop_column('reported_status')
