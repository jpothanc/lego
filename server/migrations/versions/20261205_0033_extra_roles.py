"""More than one access level: app_user.extra_roles (Admin and Risk team on top of the main level)

Revision ID: 0033
Revises: 0032
Create Date: 2026-12-05
"""
from alembic import op
import sqlalchemy as sa

revision = '0033'
down_revision = '0032'
branch_labels = None
depends_on = None


def _schema():
    if op.get_bind().dialect.name != 'mssql':
        return None
    from app.core.settings import get_settings
    return get_settings().database.schema_name or 'lego'


def upgrade() -> None:
    with op.batch_alter_table('app_user', schema=_schema()) as b:
        b.add_column(sa.Column('extra_roles', sa.String(60)))


def downgrade() -> None:
    with op.batch_alter_table('app_user', schema=_schema()) as b:
        b.drop_column('extra_roles')
