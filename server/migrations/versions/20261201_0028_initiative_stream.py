"""Initiatives belong to a stream; the risk team sits in streams

Revision ID: 0028
Revises: 0027
Create Date: 2026-12-01
"""
from alembic import op
import sqlalchemy as sa

revision = '0028'
down_revision = '0027'
branch_labels = None
depends_on = None


def _schema():
    if op.get_bind().dialect.name != 'mssql':
        return None
    from app.core.settings import get_settings
    return get_settings().database.schema_name or 'lego'


def upgrade() -> None:
    sch = _schema()
    op.add_column('initiative', sa.Column('stream_id', sa.Integer(), nullable=True), schema=sch)
    op.create_index('ix_initiative_stream', 'initiative', ['stream_id'], schema=sch)
    if op.get_bind().dialect.name != 'mssql':
        return
    c, s = op.get_bind(), sch
    # An initiative goes to the one stream all its rows are in, or the only stream there is. Otherwise it stays shared.
    streams = [r[0] for r in c.execute(sa.text("SELECT id FROM [%s].team WHERE active = 1" % s)).all()]
    for iid, lo, hi, missing in c.execute(sa.text(
            "SELECT i.id, MIN(COALESCE(a.stream_id, x.stream_id)), MAX(COALESCE(a.stream_id, x.stream_id)), "
            "SUM(CASE WHEN x.id IS NOT NULL AND COALESCE(a.stream_id, x.stream_id) IS NULL THEN 1 ELSE 0 END) "
            "FROM [%s].initiative i LEFT JOIN [%s].initiative_item x ON x.initiative_id = i.id "
            "LEFT JOIN [%s].application a ON a.id = x.application_id GROUP BY i.id" % (s, s, s))).all():
        one = lo if lo is not None and lo == hi and not missing else streams[0] if lo is None and len(streams) == 1 else None
        if one is not None:
            c.execute(sa.text("UPDATE [%s].initiative SET stream_id = :t WHERE id = :i" % s), {"t": one, "i": iid})
    # Until now the risk team saw every stream: keep that, as membership an admin can narrow.
    c.execute(sa.text(
        "INSERT INTO [%s].team_member (team_id, user_id, role, added_at, added_by) "
        "SELECT t.id, LOWER(u.user_id), 'member', SYSUTCDATETIME(), 'system:0028' FROM [%s].team t CROSS JOIN [%s].app_user u "
        "WHERE t.active = 1 AND u.active = 1 AND u.role = 'risk_member' AND NOT EXISTS "
        "(SELECT 1 FROM [%s].team_member m WHERE m.team_id = t.id AND LOWER(m.user_id) = LOWER(u.user_id))" % (s, s, s, s)))


def downgrade() -> None:
    sch = _schema()
    op.drop_index('ix_initiative_stream', table_name='initiative', schema=sch)
    op.drop_column('initiative', 'stream_id', schema=sch)
