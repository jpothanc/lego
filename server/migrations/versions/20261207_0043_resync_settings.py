"""Remembered resync settings per initiative: status column, status words, header names, column owners.

Revision ID: 0043
Revises: 0042
Create Date: 2026-12-07
"""
from alembic import op
import sqlalchemy as sa

revision = '0043'
down_revision = '0042'
branch_labels = None
depends_on = None


def _schema():
    if op.get_bind().dialect.name != 'mssql':
        return None
    from app.core.settings import get_settings
    return get_settings().database.schema_name or 'lego'


def upgrade() -> None:
    op.add_column('initiative_schema', sa.Column('resync', sa.UnicodeText()), schema=_schema())


def downgrade() -> None:
    op.drop_column('initiative_schema', 'resync', schema=_schema())
