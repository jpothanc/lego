"""report templates, schedules, and run log

Revision ID: 0010
Revises: 0009
Create Date: 2026-11-27
"""
from alembic import op
import sqlalchemy as sa

revision = '0010'
down_revision = '0009'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'report_template',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('template_key', sa.String(length=80), nullable=False),
        sa.Column('name', sa.Unicode(length=160), nullable=False),
        sa.Column('description', sa.Unicode(length=500), nullable=True),
        sa.Column('definition', sa.UnicodeText(), nullable=False),
        sa.Column('sort_order', sa.Integer(), server_default='0', nullable=False),
        sa.Column('active', sa.Boolean(), server_default='1', nullable=False),
        sa.Column('system', sa.Boolean(), server_default='0', nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('created_by', sa.Unicode(length=128), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.Column('updated_by', sa.Unicode(length=128), nullable=False),
        sa.Column('version', sa.Integer(), server_default='1', nullable=False),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_report_template')),
        sa.UniqueConstraint('template_key', name=op.f('uq_report_template_template_key')),
    )
    op.create_table(
        'report_schedule',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('template_id', sa.Integer(), nullable=False),
        sa.Column('name', sa.Unicode(length=160), nullable=False),
        sa.Column('cadence', sa.String(length=20), server_default='daily', nullable=False),
        sa.Column('weekday', sa.Integer(), nullable=True),
        sa.Column('hour_local', sa.Integer(), server_default='8', nullable=False),
        sa.Column('email_groups', sa.UnicodeText(), server_default='[]', nullable=False),
        sa.Column('enabled', sa.Boolean(), server_default='1', nullable=False),
        sa.Column('last_run_at', sa.DateTime(), nullable=True),
        sa.Column('last_status', sa.String(length=40), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('created_by', sa.Unicode(length=128), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.Column('updated_by', sa.Unicode(length=128), nullable=False),
        sa.Column('version', sa.Integer(), server_default='1', nullable=False),
        sa.ForeignKeyConstraint(['template_id'], ['report_template.id'],
                                name=op.f('fk_report_schedule_template_id_report_template')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_report_schedule')),
    )
    op.create_index('ix_report_schedule_template', 'report_schedule', ['template_id'], unique=False)
    op.create_table(
        'report_run',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('template_id', sa.Integer(), nullable=False),
        sa.Column('schedule_id', sa.Integer(), nullable=True),
        sa.Column('triggered_by', sa.Unicode(length=128), nullable=False),
        sa.Column('kind', sa.String(length=20), nullable=False),
        sa.Column('recipient_count', sa.Integer(), server_default='0', nullable=False),
        sa.Column('row_count', sa.Integer(), server_default='0', nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('detail', sa.Unicode(length=1000), nullable=True),
        sa.Column('ran_at', sa.DateTime(), nullable=False),
        sa.Column('correlation_id', sa.String(length=64), nullable=True),
        sa.ForeignKeyConstraint(['template_id'], ['report_template.id'],
                                name=op.f('fk_report_run_template_id_report_template')),
        sa.ForeignKeyConstraint(['schedule_id'], ['report_schedule.id'],
                                name=op.f('fk_report_run_schedule_id_report_schedule')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_report_run')),
    )
    op.create_index('ix_report_run_ran_at', 'report_run', ['ran_at'], unique=False)

    from app.db.report_seed import install_report_templates
    install_report_templates(op.get_bind())


def downgrade() -> None:
    op.drop_index('ix_report_run_ran_at', table_name='report_run')
    op.drop_table('report_run')
    op.drop_index('ix_report_schedule_template', table_name='report_schedule')
    op.drop_table('report_schedule')
    op.drop_table('report_template')
