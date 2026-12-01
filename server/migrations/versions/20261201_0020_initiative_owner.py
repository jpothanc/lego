"""initiative owner and status (risk team member assignee)

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-01
"""
from alembic import op
import sqlalchemy as sa

revision = '0020'
down_revision = '0019'
branch_labels = None
depends_on = None


def _schema():
    if op.get_bind().dialect.name != 'mssql':
        return None
    from app.core.settings import get_settings
    return get_settings().database.schema_name or 'lego'


def upgrade() -> None:
    sch = _schema()
    op.add_column('initiative', sa.Column('status', sa.String(length=20), server_default='active', nullable=False), schema=sch)
    op.add_column('initiative', sa.Column('owner', sa.Unicode(length=128), nullable=True), schema=sch)
    op.create_index('ix_initiative_owner', 'initiative', ['owner'], schema=sch)


def downgrade() -> None:
    sch = _schema()
    op.drop_index('ix_initiative_owner', table_name='initiative', schema=sch)
    if sch:
        op.drop_column('initiative', 'owner', schema=sch, mssql_drop_default=True)
        op.drop_column('initiative', 'status', schema=sch, mssql_drop_default=True)
    else:
        op.drop_column('initiative', 'owner')
        op.drop_column('initiative', 'status')
