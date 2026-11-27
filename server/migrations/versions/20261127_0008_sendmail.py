"""notification email via local sendmail

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-27
"""
from alembic import op
import sqlalchemy as sa

revision = '0008'
down_revision = '0007'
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
        op.add_column('notification_setting',
                      sa.Column('sendmail_path', sa.Unicode(length=300),
                                server_default='/usr/sbin/sendmail', nullable=False),
                      schema=sch)
    else:
        with op.batch_alter_table('notification_setting') as b:
            b.add_column(sa.Column('sendmail_path', sa.Unicode(length=300),
                                   server_default='/usr/sbin/sendmail', nullable=False))


def downgrade() -> None:
    sch = _schema()
    if sch:
        op.drop_column('notification_setting', 'sendmail_path', schema=sch)
    else:
        with op.batch_alter_table('notification_setting') as b:
            b.drop_column('sendmail_path')
