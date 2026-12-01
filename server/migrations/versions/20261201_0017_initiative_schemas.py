"""initiative schemas, schema templates and initiative items

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-01
"""
from alembic import op
import sqlalchemy as sa

revision = '0017'
down_revision = '0016'
branch_labels = None
depends_on = None


def _schema():
    if op.get_bind().dialect.name != 'mssql':
        return None
    from app.core.settings import get_settings
    return get_settings().database.schema_name or 'lego'


def _audit():
    return [
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('created_by', sa.Unicode(length=128), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.Column('updated_by', sa.Unicode(length=128), nullable=False),
        sa.Column('version', sa.Integer(), server_default='1', nullable=False),
    ]


def upgrade() -> None:
    sch = _schema()
    op.create_table(
        'schema_template',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('name', sa.Unicode(length=160), nullable=False),
        sa.Column('description', sa.Unicode(length=500), nullable=True),
        sa.Column('columns', sa.UnicodeText(), nullable=False),
        sa.Column('key_column', sa.String(length=60), nullable=True),
        *_audit(),
        sa.PrimaryKeyConstraint('id', name='pk_schema_template'),
        sa.UniqueConstraint('name', name='uq_schema_template_name'),
        schema=sch)
    op.create_table(
        'initiative_schema',
        sa.Column('initiative_id', sa.Integer(), autoincrement=False, nullable=False),
        sa.Column('columns', sa.UnicodeText(), nullable=False),
        sa.Column('key_column', sa.String(length=60), nullable=True),
        sa.Column('template_name', sa.Unicode(length=160), nullable=True),
        *_audit(),
        sa.PrimaryKeyConstraint('initiative_id', name='pk_initiative_schema'),
        schema=sch)
    op.create_table(
        'initiative_item',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('initiative_id', sa.Integer(), nullable=False),
        sa.Column('application_id', sa.Integer(), nullable=True),
        sa.Column('stream_id', sa.Integer(), nullable=True),
        sa.Column('risk_id', sa.Integer(), nullable=True),
        sa.Column('status', sa.String(length=20), server_default='todo', nullable=False),
        sa.Column('owner', sa.Unicode(length=128), nullable=True),
        sa.Column('due_date', sa.Date(), nullable=True),
        sa.Column('key_value', sa.Unicode(length=400), nullable=True),
        sa.Column('attributes', sa.UnicodeText(), server_default='{}', nullable=False),
        *_audit(),
        sa.PrimaryKeyConstraint('id', name='pk_initiative_item'),
        schema=sch)
    op.create_index('ix_initiative_item_initiative', 'initiative_item', ['initiative_id', 'status'], schema=sch)
    op.create_index('ix_initiative_item_owner', 'initiative_item', ['owner'], schema=sch)
    op.create_index('ix_initiative_item_application', 'initiative_item', ['application_id'], schema=sch)
    op.create_index('uq_initiative_item_key', 'initiative_item', ['initiative_id', 'key_value'], unique=True, schema=sch,
                    mssql_where=sa.text('key_value IS NOT NULL'), sqlite_where=sa.text('key_value IS NOT NULL'))


def downgrade() -> None:
    sch = _schema()
    for t in ('initiative_item', 'initiative_schema', 'schema_template'):
        op.drop_table(t, schema=sch)
