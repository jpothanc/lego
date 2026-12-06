"""Reports by crew: a schedule can go to crew leads (each gets only their crews' rows), and be limited to some crews

Revision ID: 0035
Revises: 0034
Create Date: 2026-12-06
"""
from alembic import op
import sqlalchemy as sa

revision = '0035'
down_revision = '0034'
branch_labels = None
depends_on = None


def _schema():
    if op.get_bind().dialect.name != 'mssql':
        return None
    from app.core.settings import get_settings
    return get_settings().database.schema_name or 'lego'


def upgrade() -> None:
    with op.batch_alter_table('report_schedule', schema=_schema()) as b:
        b.add_column(sa.Column('crew_leads', sa.Boolean(), nullable=False, server_default='0'))
        b.add_column(sa.Column('crews', sa.UnicodeText(), nullable=False, server_default='[]'))


def downgrade() -> None:
    with op.batch_alter_table('report_schedule', schema=_schema()) as b:
        b.drop_column('crews')
        b.drop_column('crew_leads')
