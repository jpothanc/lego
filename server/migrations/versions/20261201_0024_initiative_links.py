"""initiative labeled links (JSON list of {label, url})

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-01
"""
from alembic import op
import sqlalchemy as sa

revision = '0024'
down_revision = '0023'
branch_labels = None
depends_on = None


def _schema():
    if op.get_bind().dialect.name != 'mssql':
        return None
    from app.core.settings import get_settings
    return get_settings().database.schema_name or 'lego'


def upgrade() -> None:
    sch = _schema()
    op.add_column('initiative', sa.Column('links', sa.UnicodeText(), nullable=True), schema=sch)


def downgrade() -> None:
    sch = _schema()
    op.drop_column('initiative', 'links', schema=sch)
