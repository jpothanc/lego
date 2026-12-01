"""initiative soft-delete archive (archived_at / archived_by)

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-01
"""
from alembic import op
import sqlalchemy as sa

revision = '0023'
down_revision = '0022'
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
        op.add_column('initiative', sa.Column('archived_at', sa.DateTime(), nullable=True), schema=sch)
        op.add_column('initiative', sa.Column('archived_by', sa.Unicode(length=128), nullable=True), schema=sch)
        op.create_index('ix_initiative_archived_at', 'initiative', ['archived_at'], unique=False, schema=sch)
    else:
        with op.batch_alter_table('initiative') as b:
            b.add_column(sa.Column('archived_at', sa.DateTime(), nullable=True))
            b.add_column(sa.Column('archived_by', sa.Unicode(length=128), nullable=True))
        op.create_index('ix_initiative_archived_at', 'initiative', ['archived_at'], unique=False)


def downgrade() -> None:
    sch = _schema()
    op.drop_index('ix_initiative_archived_at', table_name='initiative', schema=sch)
    if sch:
        op.drop_column('initiative', 'archived_by', schema=sch)
        op.drop_column('initiative', 'archived_at', schema=sch)
    else:
        with op.batch_alter_table('initiative') as b:
            b.drop_column('archived_by')
            b.drop_column('archived_at')
