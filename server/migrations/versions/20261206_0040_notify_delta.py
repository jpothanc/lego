"""Emails to SWCI leads wait for "Notify SWCI leads": each work item keeps what its leads were last emailed (due date,
lead, note), so the next email says only what changed. Open items count as already told (no flood on the first send).

Revision ID: 0040
Revises: 0039
Create Date: 2026-12-06
"""
from alembic import op
import sqlalchemy as sa

revision = '0040'
down_revision = '0039'
branch_labels = None
depends_on = None
COLS = (('notified_at', sa.DateTime()), ('notified_due', sa.Date()), ('notified_assignee', sa.Unicode(128)), ('notified_note', sa.Unicode(1000)))


def _schema():
    if op.get_bind().dialect.name != 'mssql':
        return None
    from app.core.settings import get_settings
    return get_settings().database.schema_name or 'lego'


def upgrade() -> None:
    s = _schema()
    if op.get_bind().dialect.name == 'mssql':
        for name, typ in COLS:
            op.add_column('work_priority', sa.Column(name, typ, nullable=True), schema=s)
    else:
        with op.batch_alter_table('work_priority') as b:
            for name, typ in COLS:
                b.add_column(sa.Column(name, typ, nullable=True))
    t = sa.table('work_priority', sa.column('state', sa.String()), sa.column('assigned_at', sa.DateTime()), sa.column('due_date', sa.Date()),
                 sa.column('assignee', sa.Unicode()), sa.column('note', sa.Unicode()), *[sa.column(n) for n, _ in COLS], schema=s)
    op.execute(t.update().where(t.c.state == 'open').values(notified_at=t.c.assigned_at, notified_due=t.c.due_date,
                                                             notified_assignee=t.c.assignee, notified_note=t.c.note))


def downgrade() -> None:
    s = _schema()
    if op.get_bind().dialect.name == 'mssql':
        for name, _ in COLS:
            op.drop_column('work_priority', name, schema=s)
    else:
        with op.batch_alter_table('work_priority') as b:
            for name, _ in COLS:
                b.drop_column(name)
