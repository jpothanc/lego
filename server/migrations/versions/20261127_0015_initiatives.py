"""focused initiatives + risk_initiative link

Revision ID: 0015
Revises: 0014
Create Date: 2026-11-27
"""
from alembic import op
import sqlalchemy as sa

revision = '0015'
down_revision = '0014'
branch_labels = None
depends_on = None


def _schema():
    if op.get_bind().dialect.name != 'mssql':
        return None
    from app.core.settings import get_settings
    return get_settings().database.schema_name or 'lego'


def upgrade() -> None:
    op.create_table(
        'initiative',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('code', sa.String(length=60), nullable=False),
        sa.Column('name', sa.Unicode(length=160), nullable=False),
        sa.Column('note', sa.Unicode(length=1000), nullable=True),
        sa.Column('priority', sa.Integer(), server_default='2', nullable=False),
        sa.Column('target_date', sa.Date(), nullable=True),
        sa.Column('color', sa.String(length=20), server_default='#e60000', nullable=False),
        sa.Column('active', sa.Boolean(), server_default='1', nullable=False),
        sa.Column('sort_order', sa.Integer(), server_default='0', nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('created_by', sa.Unicode(length=128), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.Column('updated_by', sa.Unicode(length=128), nullable=False),
        sa.Column('version', sa.Integer(), server_default='1', nullable=False),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_initiative')),
        sa.UniqueConstraint('code', name=op.f('uq_initiative_code')),
    )
    sch = _schema()
    op.create_index('ix_initiative_priority', 'initiative', ['priority', 'sort_order'], unique=False, schema=sch)
    op.create_table(
        'risk_initiative',
        sa.Column('risk_id', sa.Integer(), nullable=False),
        sa.Column('initiative_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['initiative_id'], ['initiative.id'],
                                name=op.f('fk_risk_initiative_initiative_id_initiative')),
        sa.ForeignKeyConstraint(['risk_id'], ['risk.id'],
                                name=op.f('fk_risk_initiative_risk_id_risk')),
        sa.PrimaryKeyConstraint('risk_id', 'initiative_id', name=op.f('pk_risk_initiative')),
    )
    op.create_index('ix_risk_initiative_initiative', 'risk_initiative', ['initiative_id'], unique=False, schema=sch)


def downgrade() -> None:
    sch = _schema()
    op.drop_index('ix_risk_initiative_initiative', table_name='risk_initiative', schema=sch)
    op.drop_table('risk_initiative')
    op.drop_index('ix_initiative_priority', table_name='initiative', schema=sch)
    op.drop_table('initiative')
