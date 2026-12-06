"""Admins can make changes while viewing as someone (View as, "Make changes as …" switched on): each audit entry
then also names the Admin who made it, beside the person it was made as.

Revision ID: 0038
Revises: 0037
Create Date: 2026-12-06
"""
from alembic import op
import sqlalchemy as sa

revision = '0038'
down_revision = '0037'
branch_labels = None
depends_on = None


def _schema():
    if op.get_bind().dialect.name != 'mssql':
        return None
    from app.core.settings import get_settings
    return get_settings().database.schema_name or 'lego'


def upgrade() -> None:
    # Nullable, no default: existing rows are not touched (audit_event is append-only).
    if op.get_bind().dialect.name == 'mssql':
        op.add_column('audit_event', sa.Column('acted_by', sa.Unicode(128), nullable=True), schema=_schema())
    else:
        with op.batch_alter_table('audit_event') as b:
            b.add_column(sa.Column('acted_by', sa.Unicode(128), nullable=True))


def downgrade() -> None:
    if op.get_bind().dialect.name == 'mssql':
        op.drop_column('audit_event', 'acted_by', schema=_schema())
    else:
        with op.batch_alter_table('audit_event') as b:
            b.drop_column('acted_by')
