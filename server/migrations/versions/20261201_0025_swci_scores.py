"""SWCI scores: agreed dates on prioritised work, frozen scores, notes

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-01
"""
import json
from datetime import date, timezone

from alembic import op
import sqlalchemy as sa

revision = '0025'
down_revision = '0024'
branch_labels = None
depends_on = None


def _schema():
    if op.get_bind().dialect.name != 'mssql':
        return None
    from app.core.settings import get_settings
    return get_settings().database.schema_name or 'lego'


def upgrade() -> None:
    sch = _schema()
    op.add_column('work_priority', sa.Column('original_due', sa.Date(), nullable=True), schema=sch)
    op.add_column('work_priority', sa.Column('agreed_due', sa.Date(), nullable=True), schema=sch)
    op.create_table(
        'swci_score',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('application_id', sa.Integer(), nullable=False),
        sa.Column('period', sa.String(7), nullable=False),
        sa.Column('score', sa.Integer()),
        sa.Column('items', sa.Integer(), nullable=False),
        sa.Column('lead', sa.Unicode(128)),
        sa.Column('detail', sa.UnicodeText(), nullable=False),
        sa.Column('rules', sa.Integer(), nullable=False),
        sa.Column('frozen_at', sa.DateTime(), nullable=False),
        sa.UniqueConstraint('application_id', 'period', name='uq_swci_score'), schema=sch)
    op.create_index('ix_swci_score_period', 'swci_score', ['period'], schema=sch)
    op.create_table(
        'swci_score_note',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('application_id', sa.Integer(), nullable=False),
        sa.Column('period', sa.String(7), nullable=False),
        sa.Column('at', sa.DateTime(), nullable=False),
        sa.Column('actor', sa.Unicode(128), nullable=False),
        sa.Column('body', sa.Unicode(2000), nullable=False), schema=sch)
    op.create_index('ix_swci_score_note', 'swci_score_note', ['application_id', 'period'], schema=sch)

    # Rebuild past agreements from the audit trail: a date moved in time counts, one moved after it passed doesn't.
    conn = op.get_bind()
    wp = sa.table('work_priority', sa.column('id', sa.Integer), sa.column('due_date', sa.Date), sa.column('original_due', sa.Date),
                  sa.column('agreed_due', sa.Date), schema=sch)
    ev = sa.table('audit_event', sa.column('id', sa.BigInteger), sa.column('entity_type', sa.String), sa.column('entity_id', sa.String),
                  sa.column('occurred_at', sa.DateTime), sa.column('changes', sa.UnicodeText), schema=sch)
    moves = {}
    for eid, at, changes in conn.execute(sa.select(ev.c.entity_id, ev.c.occurred_at, ev.c.changes).where(
            ev.c.entity_type == 'work_priority', ev.c.changes.like('%due_date%')).order_by(ev.c.id)).all():
        for c in json.loads(changes or '[]'):
            if c.get('field') == 'due_date' and c.get('new'):
                moves.setdefault(int(eid), []).append((at.replace(tzinfo=timezone.utc).astimezone().date(), date.fromisoformat(str(c['new'])[:10])))
    for pid, due in conn.execute(sa.select(wp.c.id, wp.c.due_date)).all():
        seq = moves.get(pid) or [(due, due)]
        first = agreed = seq[0][1]
        for day, new in seq[1:]:
            if day <= agreed:
                agreed = new
        conn.execute(wp.update().where(wp.c.id == pid).values(original_due=first, agreed_due=agreed))


def downgrade() -> None:
    sch = _schema()
    op.drop_table('swci_score_note', schema=sch)
    op.drop_table('swci_score', schema=sch)
    op.drop_column('work_priority', 'agreed_due', schema=sch)
    op.drop_column('work_priority', 'original_due', schema=sch)
