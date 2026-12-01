"""Email audit: keep what was sent

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-01
"""
from alembic import op
import sqlalchemy as sa

revision = '0027'
down_revision = '0026'
branch_labels = None
depends_on = None


def _schema():
    if op.get_bind().dialect.name != 'mssql':
        return None
    from app.core.settings import get_settings
    return get_settings().database.schema_name or 'lego'


def upgrade() -> None:
    sch = _schema()
    op.add_column('mail_queue', sa.Column('body', sa.UnicodeText(), nullable=True), schema=sch)
    op.create_index('ix_mail_queue_at', 'mail_queue', ['at'], schema=sch)


def downgrade() -> None:
    sch = _schema()
    op.drop_index('ix_mail_queue_at', table_name='mail_queue', schema=sch)
    op.drop_column('mail_queue', 'body', schema=sch)
