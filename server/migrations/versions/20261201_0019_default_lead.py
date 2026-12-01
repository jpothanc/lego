"""default SWCI lead, and a lead assigned to each priority

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-01
"""
from alembic import op
import sqlalchemy as sa

revision = '0019'
down_revision = '0018'
branch_labels = None
depends_on = None


def _schema():
    if op.get_bind().dialect.name != 'mssql':
        return None
    from app.core.settings import get_settings
    return get_settings().database.schema_name or 'lego'


def upgrade() -> None:
    sch = _schema()
    op.add_column('swci_lead', sa.Column('is_default', sa.Boolean(), server_default='0', nullable=False), schema=sch)
    op.add_column('work_priority', sa.Column('assignee', sa.Unicode(length=128), nullable=True), schema=sch)
    t = sa.table('swci_lead', sa.column('application_id', sa.Integer), sa.column('user_id', sa.Unicode),
                 sa.column('added_at', sa.DateTime), sa.column('is_default', sa.Boolean), schema=sch)
    first = {}
    for app_id, uid in op.get_bind().execute(sa.select(t.c.application_id, t.c.user_id).order_by(t.c.added_at, t.c.user_id)).all():
        first.setdefault(app_id, uid)
    for app_id, uid in first.items():
        op.execute(t.update().where(t.c.application_id == app_id, t.c.user_id == uid).values(is_default=True))


def downgrade() -> None:
    sch = _schema()
    if sch:
        for table, col in (('work_priority', 'assignee'), ('swci_lead', 'is_default')):
            op.drop_column(table, col, schema=sch, mssql_drop_default=True)
    else:
        for table, col in (('work_priority', 'assignee'), ('swci_lead', 'is_default')):
            with op.batch_alter_table(table) as b:
                b.drop_column(col)
