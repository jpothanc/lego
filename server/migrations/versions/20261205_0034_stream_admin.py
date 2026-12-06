"""Admin per stream: team_member.stream_admin (a stream lead who also manages the stream's people)

Revision ID: 0034
Revises: 0033
Create Date: 2026-12-05
"""
from alembic import op
import sqlalchemy as sa

revision = '0034'
down_revision = '0033'
branch_labels = None
depends_on = None


def _schema():
    if op.get_bind().dialect.name != 'mssql':
        return None
    from app.core.settings import get_settings
    return get_settings().database.schema_name or 'lego'


def upgrade() -> None:
    with op.batch_alter_table('team_member', schema=_schema()) as b:
        b.add_column(sa.Column('stream_admin', sa.Boolean(), nullable=False, server_default='0'))


def downgrade() -> None:
    with op.batch_alter_table('team_member', schema=_schema()) as b:
        b.drop_column('stream_admin')
