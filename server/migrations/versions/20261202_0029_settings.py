"""Settings and evidence files in the database; owners must belong to an initiative

Revision ID: 0029
Revises: 0028
Create Date: 2026-12-02
"""
import json

from alembic import op
import sqlalchemy as sa

revision = '0029'
down_revision = '0028'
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
    op.create_table('app_setting',
                    sa.Column('key', sa.String(60), nullable=False), sa.Column('value', sa.UnicodeText(), nullable=False),
                    sa.Column('updated_at', sa.DateTime(), nullable=False), sa.Column('updated_by', sa.Unicode(128), nullable=False),
                    sa.PrimaryKeyConstraint('key', name='pk_app_setting'), schema=sch)
    op.create_table('risk_evidence_file',
                    sa.Column('evidence_id', sa.Integer(), autoincrement=False, nullable=False), sa.Column('content', sa.LargeBinary(), nullable=False),
                    sa.PrimaryKeyConstraint('evidence_id', name='pk_risk_evidence_file'),
                    sa.ForeignKeyConstraint(['evidence_id'], [(sch + '.' if sch else '') + 'risk_evidence.id'], name='fk_risk_evidence_file_evidence_id_risk_evidence'),
                    schema=sch)
    # Settings an older config/app.yaml still has, where they differ from the defaults.
    from app.core.context import utcnow
    from app.core.settings import CONFIG_DIR, Settings, _read_yaml
    from app.services.config_service import KEYS, get_at
    old, base = _read_yaml(CONFIG_DIR / 'app.yaml'), Settings()
    for k in KEYS:
        v = old
        for part in k.split('.'):
            v = v.get(part) if isinstance(v, dict) else None
        if v is not None and v != get_at(base, k) and KEYS[k](v):
            c.execute(sa.text("INSERT INTO %sapp_setting VALUES (:k, :v, :a, 'system:0029')" % pre).bindparams(sa.bindparam('a', type_=sa.DateTime())),
                      {'k': k, 'v': json.dumps(v), 'a': utcnow()})
    # Evidence files move in. The files themselves stay where they are; what can't be found is left alone.
    from app.services.evidence_service import evidence_root
    ins = sa.text("INSERT INTO %srisk_evidence_file VALUES (:i, :d)" % pre).bindparams(sa.bindparam('d', type_=sa.LargeBinary))
    for i, key in c.execute(sa.text("SELECT id, storage_key FROM %srisk_evidence WHERE kind = 'file'" % pre)).all():
        root = evidence_root()
        f = (root / key).resolve() if key else None
        if f and root in f.parents and f.is_file():
            c.execute(ins, {'i': i, 'd': f.read_bytes()})
    # Owners of initiatives that no longer exist, then the link that was missing since 0021.
    c.execute(sa.text("DELETE FROM %sinitiative_owner WHERE initiative_id NOT IN (SELECT id FROM %sinitiative)" % (pre, pre)))
    if sch:
        op.create_foreign_key('fk_initiative_owner_initiative_id_initiative', 'initiative_owner', 'initiative', ['initiative_id'], ['id'],
                              source_schema=sch, referent_schema=sch)


def downgrade() -> None:
    sch = _schema()
    if sch:
        op.drop_constraint('fk_initiative_owner_initiative_id_initiative', 'initiative_owner', schema=sch, type_='foreignkey')
    op.drop_table('risk_evidence_file', schema=sch)
    op.drop_table('app_setting', schema=sch)
