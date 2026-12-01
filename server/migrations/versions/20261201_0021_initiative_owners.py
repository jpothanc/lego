"""multiple risk team members per initiative

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-01
"""
from alembic import op
import sqlalchemy as sa

revision = '0021'
down_revision = '0020'
branch_labels = None
depends_on = None


def _schema():
    if op.get_bind().dialect.name != 'mssql':
        return None
    from app.core.settings import get_settings
    return get_settings().database.schema_name or 'lego'


def upgrade() -> None:
    sch = _schema()
    op.create_table(
        'initiative_owner',
        sa.Column('initiative_id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Unicode(length=128), nullable=False),
        sa.PrimaryKeyConstraint('initiative_id', 'user_id'),
        schema=sch,
    )
    op.create_index('ix_initiative_owner_user', 'initiative_owner', ['user_id'], schema=sch)
    # Copy the previous single owner into the new table.
    ini = sa.table('initiative', sa.column('id', sa.Integer), sa.column('owner', sa.Unicode), schema=sch)
    own = sa.table('initiative_owner', sa.column('initiative_id', sa.Integer), sa.column('user_id', sa.Unicode), schema=sch)
    rows = op.get_bind().execute(sa.select(ini.c.id, ini.c.owner).where(ini.c.owner.isnot(None))).all()
    if rows:
        op.get_bind().execute(own.insert(), [{"initiative_id": i, "user_id": u} for i, u in rows if u])
    op.drop_index('ix_initiative_owner', table_name='initiative', schema=sch)
    # owner had no server default — mssql_drop_default would emit invalid SQL when none exists.
    op.drop_column('initiative', 'owner', schema=sch)


def downgrade() -> None:
    sch = _schema()
    op.add_column('initiative', sa.Column('owner', sa.Unicode(length=128), nullable=True), schema=sch)
    op.create_index('ix_initiative_owner', 'initiative', ['owner'], schema=sch)
    ini = sa.table('initiative', sa.column('id', sa.Integer), sa.column('owner', sa.Unicode), schema=sch)
    own = sa.table('initiative_owner', sa.column('initiative_id', sa.Integer), sa.column('user_id', sa.Unicode), schema=sch)
    # Keep one owner on downgrade (arbitrary first).
    seen = set()
    for iid, uid in op.get_bind().execute(sa.select(own.c.initiative_id, own.c.user_id).order_by(own.c.user_id)).all():
        if iid in seen:
            continue
        seen.add(iid)
        op.get_bind().execute(ini.update().where(ini.c.id == iid).values(owner=uid))
    op.drop_index('ix_initiative_owner_user', table_name='initiative_owner', schema=sch)
    op.drop_table('initiative_owner', schema=sch)
