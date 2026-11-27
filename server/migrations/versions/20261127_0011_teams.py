"""teams, team members, risk.assigned_team_id

Revision ID: 0011
Revises: 0010
Create Date: 2026-11-27
"""
from alembic import op
import sqlalchemy as sa

revision = '0011'
down_revision = '0010'
branch_labels = None
depends_on = None


def _schema():
    if op.get_bind().dialect.name != 'mssql':
        return None
    from app.core.settings import get_settings
    return get_settings().database.schema_name or 'lego'


def upgrade() -> None:
    op.create_table(
        'team',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('code', sa.String(length=60), nullable=False),
        sa.Column('name', sa.Unicode(length=160), nullable=False),
        sa.Column('description', sa.Unicode(length=500), nullable=True),
        sa.Column('email', sa.Unicode(length=256), nullable=True),
        sa.Column('color', sa.String(length=20), nullable=True),
        sa.Column('active', sa.Boolean(), server_default='1', nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('created_by', sa.Unicode(length=128), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.Column('updated_by', sa.Unicode(length=128), nullable=False),
        sa.Column('version', sa.Integer(), server_default='1', nullable=False),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_team')),
        sa.UniqueConstraint('code', name=op.f('uq_team_code')),
    )
    op.create_table(
        'team_member',
        sa.Column('team_id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Unicode(length=128), nullable=False),
        sa.Column('role', sa.String(length=20), server_default='member', nullable=False),
        sa.Column('added_at', sa.DateTime(), nullable=False),
        sa.Column('added_by', sa.Unicode(length=128), nullable=False),
        sa.ForeignKeyConstraint(['team_id'], ['team.id'], name=op.f('fk_team_member_team_id_team')),
        sa.PrimaryKeyConstraint('team_id', 'user_id', name=op.f('pk_team_member')),
    )
    sch = _schema()
    op.create_index('ix_team_member_user', 'team_member', ['user_id'], unique=False, schema=sch)
    if sch:
        op.add_column('risk', sa.Column('assigned_team_id', sa.Integer(), nullable=True), schema=sch)
    else:
        with op.batch_alter_table('risk') as b:
            b.add_column(sa.Column('assigned_team_id', sa.Integer(), nullable=True))
    op.create_index('ix_risk_assigned_team', 'risk', ['assigned_team_id'], unique=False, schema=sch)


def downgrade() -> None:
    sch = _schema()
    op.drop_index('ix_risk_assigned_team', table_name='risk', schema=sch)
    if sch:
        op.drop_column('risk', 'assigned_team_id', schema=sch)
    else:
        with op.batch_alter_table('risk') as b:
            b.drop_column('assigned_team_id')
    op.drop_index('ix_team_member_user', table_name='team_member', schema=sch)
    op.drop_table('team_member')
    op.drop_table('team')
