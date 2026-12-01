"""initiative item external verify fields

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-01
"""
from alembic import op
import sqlalchemy as sa

revision = '0022'
down_revision = '0021'
branch_labels = None
depends_on = None


def _schema():
    if op.get_bind().dialect.name != 'mssql':
        return None
    from app.core.settings import get_settings
    return get_settings().database.schema_name or 'lego'


def upgrade() -> None:
    sch = _schema()
    op.add_column('initiative_item', sa.Column('external_status', sa.String(length=12), nullable=True), schema=sch)
    op.add_column('initiative_item', sa.Column('external_checked_at', sa.DateTime(), nullable=True), schema=sch)
    op.add_column('initiative_item', sa.Column('external_checked_by', sa.Unicode(length=128), nullable=True), schema=sch)
    op.add_column('initiative_item', sa.Column('external_note', sa.Unicode(length=1000), nullable=True), schema=sch)


def downgrade() -> None:
    sch = _schema()
    for col in ('external_note', 'external_checked_by', 'external_checked_at', 'external_status'):
        if sch:
            op.drop_column('initiative_item', col, schema=sch, mssql_drop_default=True)
        else:
            op.drop_column('initiative_item', col)
