"""email groups (distribution lists) + rule.email_groups

Revision ID: 0009
Revises: 0008
Create Date: 2026-11-27
"""
from alembic import op
import sqlalchemy as sa

revision = '0009'
down_revision = '0008'
branch_labels = None
depends_on = None


def _schema():
    if op.get_bind().dialect.name != 'mssql':
        return None
    from app.core.settings import get_settings
    return get_settings().database.schema_name or 'lego'


def upgrade() -> None:
    op.create_table(
        'email_group',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('group_key', sa.String(length=80), nullable=False),
        sa.Column('name', sa.Unicode(length=160), nullable=False),
        sa.Column('description', sa.Unicode(length=500), nullable=True),
        sa.Column('active', sa.Boolean(), server_default='1', nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('created_by', sa.Unicode(length=128), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.Column('updated_by', sa.Unicode(length=128), nullable=False),
        sa.Column('version', sa.Integer(), server_default='1', nullable=False),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_email_group')),
        sa.UniqueConstraint('group_key', name=op.f('uq_email_group_group_key')),
    )
    op.create_table(
        'email_group_member',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('group_id', sa.Integer(), nullable=False),
        sa.Column('kind', sa.String(length=20), nullable=False),
        sa.Column('user_id', sa.Unicode(length=128), nullable=True),
        sa.Column('email', sa.Unicode(length=256), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('created_by', sa.Unicode(length=128), nullable=False),
        sa.ForeignKeyConstraint(['group_id'], ['email_group.id'], name=op.f('fk_email_group_member_group_id_email_group')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_email_group_member')),
    )
    op.create_index('ix_email_group_member_group', 'email_group_member', ['group_id'], unique=False)
    op.create_index('ix_email_group_member_user', 'email_group_member', ['group_id', 'user_id'], unique=False)
    op.create_index('ix_email_group_member_email', 'email_group_member', ['group_id', 'email'], unique=False)

    sch = _schema()
    if sch:
        op.add_column('notification_rule',
                      sa.Column('email_groups', sa.UnicodeText(), server_default='[]', nullable=False),
                      schema=sch)
    else:
        with op.batch_alter_table('notification_rule') as b:
            b.add_column(sa.Column('email_groups', sa.UnicodeText(), server_default='[]', nullable=False))


def downgrade() -> None:
    sch = _schema()
    if sch:
        op.drop_column('notification_rule', 'email_groups', schema=sch)
    else:
        with op.batch_alter_table('notification_rule') as b:
            b.drop_column('email_groups')
    op.drop_index('ix_email_group_member_email', table_name='email_group_member')
    op.drop_index('ix_email_group_member_user', table_name='email_group_member')
    op.drop_index('ix_email_group_member_group', table_name='email_group_member')
    op.drop_table('email_group_member')
    op.drop_table('email_group')
