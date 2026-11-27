"""streams: teams become streams (stream lead / risk lead / member), applications
belong to a stream, and "see all risks" becomes an admin-only "see all streams".

Revision ID: 0016
Revises: 0015
Create Date: 2026-11-27
"""
from alembic import op
import sqlalchemy as sa

revision = '0016'
down_revision = '0015'
branch_labels = None
depends_on = None


def _schema():
    if op.get_bind().dialect.name != 'mssql':
        return None
    from app.core.settings import get_settings
    return get_settings().database.schema_name or 'lego'


def upgrade() -> None:
    sch = _schema()
    if sch:
        op.add_column('application', sa.Column('stream_id', sa.Integer(), nullable=True), schema=sch)
    else:
        with op.batch_alter_table('application') as b:
            b.add_column(sa.Column('stream_id', sa.Integer(), nullable=True))
    op.create_index('ix_application_stream', 'application', ['stream_id'], unique=False, schema=sch)
    op.create_index('ix_risk_created_by', 'risk', ['created_by'], unique=False, schema=sch)
    tm = sa.table('team_member', sa.column('role', sa.String), schema=sch)
    op.execute(tm.update().where(tm.c.role == 'lead').values(role='risk_lead'))
    rp = sa.table('role_permission', sa.column('role', sa.String), sa.column('permission', sa.String), schema=sch)
    # Visibility is now by stream; seeing every stream is an admin power.
    op.execute(rp.delete().where(rp.c.role == 'user').where(rp.c.permission == 'risk.read_all'))


def downgrade() -> None:
    sch = _schema()
    op.drop_index('ix_risk_created_by', table_name='risk', schema=sch)
    op.drop_index('ix_application_stream', table_name='application', schema=sch)
    if sch:
        op.drop_column('application', 'stream_id', schema=sch)
    else:
        with op.batch_alter_table('application') as b:
            b.drop_column('stream_id')
    tm = sa.table('team_member', sa.column('role', sa.String), schema=sch)
    op.execute(tm.update().where(tm.c.role.in_(['risk_lead', 'stream_lead'])).values(role='lead'))
