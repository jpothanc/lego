"""risk soft-delete archive (archived_at / archived_by)

Revision ID: 0014
Revises: 0013
Create Date: 2026-11-27
"""
from alembic import op
import sqlalchemy as sa

revision = '0014'
down_revision = '0013'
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
        op.add_column('risk', sa.Column('archived_at', sa.DateTime(), nullable=True), schema=sch)
        op.add_column('risk', sa.Column('archived_by', sa.Unicode(length=128), nullable=True), schema=sch)
        op.create_index('ix_risk_archived_at', 'risk', ['archived_at'], unique=False, schema=sch)
    else:
        with op.batch_alter_table('risk') as b:
            b.add_column(sa.Column('archived_at', sa.DateTime(), nullable=True))
            b.add_column(sa.Column('archived_by', sa.Unicode(length=128), nullable=True))
        op.create_index('ix_risk_archived_at', 'risk', ['archived_at'], unique=False)


def downgrade() -> None:
    sch = _schema()
    op.drop_index('ix_risk_archived_at', table_name='risk', schema=sch)
    if sch:
        op.drop_column('risk', 'archived_by', schema=sch)
        op.drop_column('risk', 'archived_at', schema=sch)
    else:
        with op.batch_alter_table('risk') as b:
            b.drop_column('archived_by')
            b.drop_column('archived_at')
