"""Password sign-in: a short login name per person, a salted password hash, and signed-in sessions

Revision ID: 0032
Revises: 0031
Create Date: 2026-12-04
"""
import re

from alembic import op
import sqlalchemy as sa

revision = '0032'
down_revision = '0031'
branch_labels = None
depends_on = None


def _schema():
    if op.get_bind().dialect.name != 'mssql':
        return None
    from app.core.settings import get_settings
    return get_settings().database.schema_name or 'lego'


def upgrade() -> None:
    sch, c = _schema(), op.get_bind()
    pre = '[%s].' % sch if sch else ''
    with op.batch_alter_table('app_user', schema=sch) as b:
        b.add_column(sa.Column('login_name', sa.String(20)))
        b.add_column(sa.Column('password_hash', sa.String(255)))
        b.add_column(sa.Column('password_set_at', sa.DateTime()))
        b.add_column(sa.Column('failed_logins', sa.Integer(), nullable=False, server_default='0'))
        b.add_column(sa.Column('locked_until', sa.DateTime()))
    # Everyone gets a login name now, from their user id; admins can change it.
    from app.services.auth_service import suggest_login
    taken = set()
    for pk, uid in c.execute(sa.text("SELECT id, user_id FROM %sapp_user ORDER BY id" % pre)).all():
        name = suggest_login(uid, taken)
        taken.add(name)
        c.execute(sa.text("UPDATE %sapp_user SET login_name = :n WHERE id = :i" % pre), {'n': name, 'i': pk})
    op.create_index('ux_app_user_login', 'app_user', ['login_name'], unique=True, schema=sch,
                    mssql_where=sa.text('login_name IS NOT NULL'), sqlite_where=sa.text('login_name IS NOT NULL'))
    op.create_table(
        'user_session',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('token_hash', sa.String(64), nullable=False),
        sa.Column('user_id', sa.Unicode(128), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('expires_at', sa.DateTime(), nullable=False),
        sa.Column('last_seen_at', sa.DateTime(), nullable=False),
        sa.Column('ip', sa.String(64)),
        sa.Column('user_agent', sa.Unicode(300)),
        sa.UniqueConstraint('token_hash', name='uq_user_session_token_hash'),
        schema=sch)
    op.create_index('ix_user_session_user', 'user_session', ['user_id'], schema=sch)


def downgrade() -> None:
    sch = _schema()
    op.drop_index('ix_user_session_user', 'user_session', schema=sch)
    op.drop_table('user_session', schema=sch)
    op.drop_index('ux_app_user_login', 'app_user', schema=sch)
    with op.batch_alter_table('app_user', schema=sch) as b:
        for col in ('locked_until', 'failed_logins', 'password_set_at', 'password_hash', 'login_name'):
            b.drop_column(col)
