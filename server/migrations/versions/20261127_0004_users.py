"""users and role permissions

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-27
"""
from alembic import op
import sqlalchemy as sa

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'app_user',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('user_id', sa.Unicode(length=128), nullable=False),
        sa.Column('display_name', sa.Unicode(length=200), nullable=False),
        sa.Column('email', sa.Unicode(length=256), nullable=True),
        sa.Column('role', sa.String(length=20), nullable=False),
        sa.Column('active', sa.Boolean(), server_default='1', nullable=False),
        sa.Column('last_seen_at', sa.DateTime(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('created_by', sa.Unicode(length=128), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.Column('updated_by', sa.Unicode(length=128), nullable=False),
        sa.Column('version', sa.Integer(), server_default='1', nullable=False),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_app_user')),
        sa.UniqueConstraint('user_id', name=op.f('uq_app_user_user_id')),
    )
    op.create_table(
        'role_permission',
        sa.Column('role', sa.String(length=20), nullable=False),
        sa.Column('permission', sa.String(length=60), nullable=False),
        sa.PrimaryKeyConstraint('role', 'permission', name=op.f('pk_role_permission')),
    )
    from app.db.users_seed import install_access
    install_access(op.get_bind())


def downgrade() -> None:
    op.drop_table('role_permission')
    op.drop_table('app_user')
