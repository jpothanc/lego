"""risk scoring, approvals with expiry, follows and in-app inbox

Revision ID: 0013
Revises: 0012
Create Date: 2026-11-27
"""
from alembic import op
import sqlalchemy as sa

revision = '0013'
down_revision = '0012'
branch_labels = None
depends_on = None

RISK_COLS = [('likelihood', sa.Integer()), ('impact', sa.Integer()), ('inherent_score', sa.Integer()),
             ('residual_likelihood', sa.Integer()), ('residual_impact', sa.Integer()),
             ('residual_score', sa.Integer()), ('accepted_until', sa.Date())]


def _schema():
    if op.get_bind().dialect.name != 'mssql':
        return None
    from app.core.settings import get_settings
    return get_settings().database.schema_name or 'lego'


def upgrade() -> None:
    sch = _schema()
    if sch:
        for name, typ in RISK_COLS:
            op.add_column('risk', sa.Column(name, typ, nullable=True), schema=sch)
        op.add_column('status_transition', sa.Column('requires_approval', sa.Boolean(), server_default='0', nullable=False), schema=sch)
        op.add_column('status_transition', sa.Column('requires_expiry', sa.Boolean(), server_default='0', nullable=False), schema=sch)
    else:
        with op.batch_alter_table('risk') as b:
            for name, typ in RISK_COLS:
                b.add_column(sa.Column(name, typ, nullable=True))
        with op.batch_alter_table('status_transition') as b:
            b.add_column(sa.Column('requires_approval', sa.Boolean(), server_default='0', nullable=False))
            b.add_column(sa.Column('requires_expiry', sa.Boolean(), server_default='0', nullable=False))
    op.create_index('ix_risk_inherent_score', 'risk', ['inherent_score'], schema=sch)
    op.create_index('ix_risk_accepted_until', 'risk', ['accepted_until'], schema=sch)

    op.create_table(
        'risk_approval',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('risk_id', sa.Integer(), nullable=False),
        sa.Column('from_status', sa.String(length=40), nullable=False),
        sa.Column('to_status', sa.String(length=40), nullable=False),
        sa.Column('status', sa.String(length=20), server_default='pending', nullable=False),
        sa.Column('requested_by', sa.Unicode(length=128), nullable=False),
        sa.Column('requested_at', sa.DateTime(), nullable=False),
        sa.Column('approver', sa.Unicode(length=128), nullable=False),
        sa.Column('reason', sa.Unicode(length=1000), nullable=True),
        sa.Column('evidence', sa.UnicodeText(), nullable=True),
        sa.Column('expires_on', sa.Date(), nullable=True),
        sa.Column('decided_by', sa.Unicode(length=128), nullable=True),
        sa.Column('decided_at', sa.DateTime(), nullable=True),
        sa.Column('decision_note', sa.Unicode(length=1000), nullable=True),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_risk_approval')),
    )
    op.create_index('ix_risk_approval_pending', 'risk_approval', ['status', 'approver'], schema=sch)
    op.create_index('ix_risk_approval_risk', 'risk_approval', ['risk_id'], schema=sch)
    op.create_table(
        'risk_follow',
        sa.Column('risk_id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Unicode(length=128), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('risk_id', 'user_id', name=op.f('pk_risk_follow')),
    )
    op.create_index('ix_risk_follow_user', 'risk_follow', ['user_id'], schema=sch)
    op.create_table(
        'inbox_item',
        sa.Column('id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), autoincrement=True, nullable=False),
        sa.Column('user_id', sa.Unicode(length=128), nullable=False),
        sa.Column('kind', sa.String(length=30), nullable=False),
        sa.Column('risk_id', sa.Integer(), nullable=True),
        sa.Column('title', sa.Unicode(length=300), nullable=False),
        sa.Column('body', sa.Unicode(length=1000), nullable=True),
        sa.Column('actor', sa.Unicode(length=128), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('read_at', sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_inbox_item')),
    )
    op.create_index('ix_inbox_item_user', 'inbox_item', ['user_id', 'read_at', 'created_at'], schema=sch)

    bind = op.get_bind()
    from app.db.top3_seed import upgrade_data
    upgrade_data(bind)


def downgrade() -> None:
    sch = _schema()
    op.drop_index('ix_inbox_item_user', table_name='inbox_item', schema=sch)
    op.drop_table('inbox_item')
    op.drop_index('ix_risk_follow_user', table_name='risk_follow', schema=sch)
    op.drop_table('risk_follow')
    op.drop_index('ix_risk_approval_risk', table_name='risk_approval', schema=sch)
    op.drop_index('ix_risk_approval_pending', table_name='risk_approval', schema=sch)
    op.drop_table('risk_approval')
    op.drop_index('ix_risk_accepted_until', table_name='risk', schema=sch)
    op.drop_index('ix_risk_inherent_score', table_name='risk', schema=sch)
    if sch:
        op.drop_column('status_transition', 'requires_expiry', schema=sch)
        op.drop_column('status_transition', 'requires_approval', schema=sch)
        for name, _ in reversed(RISK_COLS):
            op.drop_column('risk', name, schema=sch)
    else:
        with op.batch_alter_table('status_transition') as b:
            b.drop_column('requires_expiry')
            b.drop_column('requires_approval')
        with op.batch_alter_table('risk') as b:
            for name, _ in reversed(RISK_COLS):
                b.drop_column(name)
