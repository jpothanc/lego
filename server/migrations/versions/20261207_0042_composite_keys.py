"""Several columns together can identify an initiative row (stored as "a,b"), for paste and resync.

Revision ID: 0042
Revises: 0041
Create Date: 2026-12-07
"""
from alembic import op
import sqlalchemy as sa

revision = '0042'
down_revision = '0041'
branch_labels = None
depends_on = None


def _schema():
    if op.get_bind().dialect.name != 'mssql':
        return None
    from app.core.settings import get_settings
    return get_settings().database.schema_name or 'lego'


def upgrade() -> None:
    if op.get_bind().dialect.name != 'mssql':
        return      # sqlite doesn't hold text to a length
    s = _schema()
    for t in ('initiative_schema', 'schema_template'):
        op.alter_column(t, 'key_column', existing_type=sa.String(60), type_=sa.String(400), existing_nullable=True, schema=s)


def downgrade() -> None:
    if op.get_bind().dialect.name != 'mssql':
        return
    s = _schema()
    for t in ('initiative_schema', 'schema_template'):
        op.alter_column(t, 'key_column', existing_type=sa.String(400), type_=sa.String(60), existing_nullable=True, schema=s)
