"""value lists (admin-managed dropdown values)

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-27
"""
from alembic import op
import sqlalchemy as sa

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'value_list',
        sa.Column('list_key', sa.String(length=60), nullable=False),
        sa.Column('label', sa.Unicode(length=120), nullable=False),
        sa.Column('description', sa.Unicode(length=500), nullable=True),
        sa.Column('strict', sa.Boolean(), server_default='0', nullable=False),
        sa.Column('system', sa.Boolean(), server_default='0', nullable=False),
        sa.PrimaryKeyConstraint('list_key', name=op.f('pk_value_list')),
    )
    op.create_table(
        'value_list_item',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('list_key', sa.String(length=60), nullable=False),
        sa.Column('value', sa.Unicode(length=120), nullable=False),
        sa.Column('label', sa.Unicode(length=120), nullable=False),
        sa.Column('color', sa.String(length=20), nullable=True),
        sa.Column('sort_order', sa.Integer(), server_default='0', nullable=False),
        sa.Column('active', sa.Boolean(), server_default='1', nullable=False),
        sa.ForeignKeyConstraint(['list_key'], ['value_list.list_key'], name=op.f('fk_value_list_item_list_key_value_list')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_value_list_item')),
        sa.UniqueConstraint('list_key', 'value', name=op.f('uq_value_list_item_list_key_value')),
    )
    op.create_index('ix_value_list_item_list', 'value_list_item', ['list_key', 'sort_order'], unique=False)

    # Install the system lists and backfill suggestions from existing data.
    from app.db.value_lists import install_system_lists
    install_system_lists(op.get_bind())


def downgrade() -> None:
    op.drop_index('ix_value_list_item_list', table_name='value_list_item')
    op.drop_table('value_list_item')
    op.drop_table('value_list')
