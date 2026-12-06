"""Usage: where people go in Lego and for how long, for Administration > Usage.

Revision ID: 0041
Revises: 0040
Create Date: 2026-12-06
"""
from alembic import op
import sqlalchemy as sa

revision = '0041'
down_revision = '0040'
branch_labels = None
depends_on = None


def _schema():
    if op.get_bind().dialect.name != 'mssql':
        return None
    from app.core.settings import get_settings
    return get_settings().database.schema_name or 'lego'


def upgrade() -> None:
    s = _schema()
    op.create_table(
        'usage_event',
        sa.Column('id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), primary_key=True, autoincrement=True),
        sa.Column('at', sa.DateTime(), nullable=False),
        sa.Column('user_id', sa.Unicode(128), nullable=False),
        sa.Column('visit', sa.String(40)),
        sa.Column('kind', sa.String(12), nullable=False),
        sa.Column('screen', sa.Unicode(120)),
        sa.Column('name', sa.Unicode(160)),
        schema=s,
    )
    op.create_index('ix_usage_event_at', 'usage_event', ['at'], schema=s)
    op.create_index('ix_usage_event_user', 'usage_event', ['user_id', 'at'], schema=s)


def downgrade() -> None:
    s = _schema()
    op.drop_index('ix_usage_event_user', table_name='usage_event', schema=s)
    op.drop_index('ix_usage_event_at', table_name='usage_event', schema=s)
    op.drop_table('usage_event', schema=s)
