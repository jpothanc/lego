"""Recent activity is found by date (Team)

Revision ID: 0030
Revises: 0029
Create Date: 2026-12-02
"""
from alembic import op

revision = '0030'
down_revision = '0029'
branch_labels = None
depends_on = None


def _schema():
    if op.get_bind().dialect.name != 'mssql':
        return None
    from app.core.settings import get_settings
    return get_settings().database.schema_name or 'lego'


def upgrade() -> None:
    op.create_index('ix_work_update_at', 'work_update', ['at'], schema=_schema())


def downgrade() -> None:
    op.drop_index('ix_work_update_at', table_name='work_update', schema=_schema())
