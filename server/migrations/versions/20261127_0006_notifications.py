"""notification settings, rules, and delivery log

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-27
"""
from alembic import op
import sqlalchemy as sa

revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'notification_setting',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('enabled', sa.Boolean(), server_default='0', nullable=False),
        sa.Column('base_url', sa.Unicode(length=300), server_default='http://localhost:5180', nullable=False),
        sa.Column('email_enabled', sa.Boolean(), server_default='0', nullable=False),
        sa.Column('smtp_host', sa.Unicode(length=200), nullable=True),
        sa.Column('smtp_port', sa.Integer(), server_default='587', nullable=False),
        sa.Column('smtp_user', sa.Unicode(length=200), nullable=True),
        sa.Column('smtp_password', sa.Unicode(length=500), nullable=True),
        sa.Column('from_address', sa.Unicode(length=200), nullable=True),
        sa.Column('smtp_use_tls', sa.Boolean(), server_default='1', nullable=False),
        sa.Column('teams_enabled', sa.Boolean(), server_default='0', nullable=False),
        sa.Column('teams_webhook_url', sa.Unicode(length=1000), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('created_by', sa.Unicode(length=128), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.Column('updated_by', sa.Unicode(length=128), nullable=False),
        sa.Column('version', sa.Integer(), server_default='1', nullable=False),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_notification_setting')),
    )
    op.create_table(
        'notification_rule',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('rule_key', sa.String(length=80), nullable=False),
        sa.Column('name', sa.Unicode(length=160), nullable=False),
        sa.Column('kind', sa.String(length=40), nullable=False),
        sa.Column('days', sa.Integer(), nullable=True),
        sa.Column('min_days_overdue', sa.Integer(), nullable=True),
        sa.Column('channels', sa.UnicodeText(), server_default='["email"]', nullable=False),
        sa.Column('recipients', sa.UnicodeText(),
                  server_default='["remediation_owner","risk_owner"]', nullable=False),
        sa.Column('also_notify', sa.UnicodeText(), server_default='[]', nullable=False),
        sa.Column('severities', sa.UnicodeText(), server_default='[]', nullable=False),
        sa.Column('categories', sa.UnicodeText(), server_default='[]', nullable=False),
        sa.Column('cooldown_days', sa.Integer(), server_default='1', nullable=False),
        sa.Column('sort_order', sa.Integer(), server_default='0', nullable=False),
        sa.Column('active', sa.Boolean(), server_default='1', nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('created_by', sa.Unicode(length=128), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.Column('updated_by', sa.Unicode(length=128), nullable=False),
        sa.Column('version', sa.Integer(), server_default='1', nullable=False),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_notification_rule')),
        sa.UniqueConstraint('rule_key', name=op.f('uq_notification_rule_rule_key')),
    )
    op.create_table(
        'notification_delivery',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('rule_key', sa.String(length=80), nullable=False),
        sa.Column('risk_id', sa.Integer(), nullable=False),
        sa.Column('recipient', sa.Unicode(length=256), nullable=False),
        sa.Column('channel', sa.String(length=20), nullable=False),
        sa.Column('sent_at', sa.DateTime(), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('detail', sa.Unicode(length=1000), nullable=True),
        sa.Column('correlation_id', sa.String(length=64), nullable=True),
        sa.ForeignKeyConstraint(['risk_id'], ['risk.id'], name=op.f('fk_notification_delivery_risk_id_risk')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_notification_delivery')),
    )
    op.create_index('ix_notification_delivery_lookup', 'notification_delivery',
                    ['rule_key', 'risk_id', 'recipient', 'channel', 'sent_at'], unique=False)
    op.create_index('ix_notification_delivery_sent_at', 'notification_delivery',
                    ['sent_at'], unique=False)

    from app.db.notify_seed import install_notifications
    install_notifications(op.get_bind())


def downgrade() -> None:
    op.drop_index('ix_notification_delivery_sent_at', table_name='notification_delivery')
    op.drop_index('ix_notification_delivery_lookup', table_name='notification_delivery')
    op.drop_table('notification_delivery')
    op.drop_table('notification_rule')
    op.drop_table('notification_setting')
