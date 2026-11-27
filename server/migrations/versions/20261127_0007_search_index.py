"""risk.search_text: pre-lowered, binary-collation keyword index

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-27
"""
from alembic import op
import sqlalchemy as sa

revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def _schema():
    if op.get_bind().dialect.name != 'mssql':
        return None
    from app.core.settings import get_settings
    return get_settings().database.schema_name or 'lego'


def upgrade() -> None:
    sch = _schema()
    if sch:
        # BIN2: byte comparison — ~15x faster LIKE '%x%' than a linguistic collation.
        op.add_column('risk', sa.Column('search_text', sa.Unicode(length=1000, collation='Latin1_General_BIN2'),
                                        nullable=True), schema=sch)
    else:
        with op.batch_alter_table('risk') as b:
            b.add_column(sa.Column('search_text', sa.Unicode(length=1000), nullable=True))

    # Build the index for existing risks with the same code the app uses.
    from app.services.meta_service import _load_lookups_db
    from app.services.search_index import reindex_all
    bind = op.get_bind()
    reindex_all(bind, _load_lookups_db(bind))


def downgrade() -> None:
    sch = _schema()
    if sch:
        op.drop_column('risk', 'search_text', schema=sch)
    else:
        with op.batch_alter_table('risk') as b:
            b.drop_column('search_text')
