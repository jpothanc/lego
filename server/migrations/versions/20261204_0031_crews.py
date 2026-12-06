"""Crews: groups of SWCIs inside a stream, with their own people

Revision ID: 0031
Revises: 0030
Create Date: 2026-12-04
"""
from alembic import op
import sqlalchemy as sa

revision = '0031'
down_revision = '0030'
branch_labels = None
depends_on = None


def _schema():
    if op.get_bind().dialect.name != 'mssql':
        return None
    from app.core.settings import get_settings
    return get_settings().database.schema_name or 'lego'


def upgrade() -> None:
    sch = _schema()
    op.create_table(
        'crew',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('stream_id', sa.Integer(), nullable=False),
        sa.Column('name', sa.Unicode(120), nullable=False),
        sa.Column('description', sa.Unicode(500)),
        sa.Column('email', sa.Unicode(256)),
        sa.Column('color', sa.String(20)),
        sa.Column('active', sa.Boolean(), nullable=False, server_default='1'),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('created_by', sa.Unicode(128), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.Column('updated_by', sa.Unicode(128), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False, server_default='1'),
        sa.ForeignKeyConstraint(['stream_id'], ['team.id'], name='fk_crew_stream_id_team'),
        sa.UniqueConstraint('stream_id', 'name', name='uq_crew_stream_name'),
    )
    op.create_table(
        'crew_member',
        sa.Column('crew_id', sa.Integer(), primary_key=True),
        sa.Column('user_id', sa.Unicode(128), primary_key=True),
        sa.Column('role', sa.String(20), nullable=False, server_default='member'),
        sa.Column('added_at', sa.DateTime(), nullable=False),
        sa.Column('added_by', sa.Unicode(128), nullable=False),
        sa.ForeignKeyConstraint(['crew_id'], ['crew.id'], name='fk_crew_member_crew_id_crew'),
    )
    op.create_index('ix_crew_member_user', 'crew_member', ['user_id'], schema=sch)
    op.add_column('application', sa.Column('crew_id', sa.Integer(), nullable=True), schema=sch)
    op.create_index('ix_application_crew', 'application', ['crew_id'], schema=sch)
    if op.get_bind().dialect.name != 'mssql':
        return
    c, s = op.get_bind(), sch
    # The free-text crew of each SWCI becomes a crew of its stream. A crew needs a stream: without one the text goes.
    c.execute(sa.text(
        "INSERT INTO [%s].crew (stream_id, name, active, created_at, created_by, updated_at, updated_by, version) "
        "SELECT DISTINCT a.stream_id, LTRIM(RTRIM(a.crew)), 1, SYSUTCDATETIME(), 'system:0031', SYSUTCDATETIME(), 'system:0031', 1 "
        "FROM [%s].application a WHERE a.stream_id IS NOT NULL AND NULLIF(LTRIM(RTRIM(a.crew)), '') IS NOT NULL" % (s, s)))
    c.execute(sa.text(
        "UPDATE a SET a.crew_id = k.id, a.crew = k.name FROM [%s].application a JOIN [%s].crew k "
        "ON k.stream_id = a.stream_id AND k.name = LTRIM(RTRIM(a.crew))" % (s, s)))
    c.execute(sa.text("UPDATE [%s].application SET crew = NULL WHERE crew_id IS NULL AND crew IS NOT NULL" % s))
    # Crews are kept under Streams now, not as a value list.
    c.execute(sa.text("DELETE FROM [%s].value_list_item WHERE list_key = 'crew'" % s))
    c.execute(sa.text("DELETE FROM [%s].value_list WHERE list_key = 'crew'" % s))


def downgrade() -> None:
    sch = _schema()
    op.drop_index('ix_application_crew', table_name='application', schema=sch)
    op.drop_column('application', 'crew_id', schema=sch)
    op.drop_index('ix_crew_member_user', table_name='crew_member', schema=sch)
    op.drop_table('crew_member')
    op.drop_table('crew')
