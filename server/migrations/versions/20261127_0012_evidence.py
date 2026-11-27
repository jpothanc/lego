"""risk_evidence — labeled links and uploaded files

Revision ID: 0012
Revises: 0011
Create Date: 2026-11-27
"""
from alembic import op
import sqlalchemy as sa

revision = '0012'
down_revision = '0011'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'risk_evidence',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('risk_id', sa.Integer(), nullable=False),
        sa.Column('kind', sa.String(length=20), nullable=False),
        sa.Column('label', sa.Unicode(length=200), nullable=False),
        sa.Column('url', sa.Unicode(length=2000), nullable=True),
        sa.Column('file_name', sa.Unicode(length=260), nullable=True),
        sa.Column('content_type', sa.String(length=120), nullable=True),
        sa.Column('size_bytes', sa.Integer(), nullable=True),
        sa.Column('storage_key', sa.Unicode(length=500), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('created_by', sa.Unicode(length=128), nullable=False),
        sa.ForeignKeyConstraint(['risk_id'], ['risk.id'], name=op.f('fk_risk_evidence_risk_id_risk')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_risk_evidence')),
    )
    op.create_index('ix_risk_evidence_risk', 'risk_evidence', ['risk_id'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_risk_evidence_risk', table_name='risk_evidence')
    op.drop_table('risk_evidence')
