"""Default role permissions + bootstrap admins (migration and seed)."""
from __future__ import annotations

from sqlalchemy import func, insert, select

from app.core.context import utcnow
from app.db.tables import app_user, role_permission
from app.security.permissions import DEFAULT_USER_PERMISSIONS, ROLE_ADMIN, ROLE_USER


def install_access(conn, bootstrap_admins: list[str] | None = None) -> None:
    if not conn.execute(select(func.count()).select_from(role_permission)
                        .where(role_permission.c.role == ROLE_USER)).scalar():
        conn.execute(insert(role_permission), [{"role": ROLE_USER, "permission": p} for p in DEFAULT_USER_PERMISSIONS])
    from app.core.settings import get_settings
    auth = get_settings().auth
    if bootstrap_admins is None:
        bootstrap_admins = auth.bootstrap_admins
    now = utcnow()
    have = {r[0] for r in conn.execute(select(app_user.c.user_id))}
    for uid in bootstrap_admins:
        uid = uid.strip().lower()
        if uid and uid not in have:
            name = auth.dev_user_name if uid == auth.dev_user.lower() else uid
            conn.execute(insert(app_user).values(
                user_id=uid, display_name=name, role=ROLE_ADMIN, active=True, created_at=now,
                created_by="system", updated_at=now, updated_by="system", version=1))
