"""Permission catalogue and the two built-in roles."""
from __future__ import annotations

ROLE_ADMIN = "admin"
ROLE_USER = "user"
ROLE_SWCI = "swci_lead"              # sees only the work prioritised for their SWCIs (api/deps.py allow-list)
ROLE_RISK_MEMBER = "risk_member"     # Risk team: same view as risk lead; assignee of initiatives
ROLE_CREW = "crew"                   # follows their crews' SWCIs, risk team in their crews' streams plus the crew view (services/streams.py)
ROLES = (ROLE_ADMIN, ROLE_USER, ROLE_SWCI, ROLE_RISK_MEMBER, ROLE_CREW)
ROLE_LABELS = {
    ROLE_ADMIN: "Admin", ROLE_USER: "User", ROLE_SWCI: "SWCI lead", ROLE_RISK_MEMBER: "Risk team", ROLE_CREW: "Crew",
}

# Fixed permissions for Risk team (not editable in Users & access). Same working set as a User.
DEFAULT_RISK_MEMBER_PERMISSIONS = frozenset({"risk.update", "risk.transition"})

# key -> (group, label, description)
CATALOG: dict[str, tuple[str, str, str]] = {
    "risk.read_all": ("Risks", "See all streams", "Every risk in every stream. Without it, people see their streams' risks plus risks they are named on."),
    "risk.create": ("Risks", "Raise risks", "Create risks with Quick add, the full form or bulk import."),
    "risk.update": ("Risks", "Edit risks", "Change details, owners, due dates, tags; bulk update; edit in the grid."),
    "risk.transition": ("Risks", "Move risks through the lifecycle", "Start, block, submit for validation, reopen."),
    "risk.accept": ("Risks", "Accept or defer risks", "Formally accept a risk or defer it (with reason and evidence)."),
    "risk.close": ("Risks", "Validate & close risks", "Close validated risks and reopen closed ones."),
    "risk.archive": ("Risks", "Archive risks", "Move risks to the archive (admins can restore or permanently delete)."),
    "application.write": ("Applications", "Manage applications", "Register applications and edit their profile."),
    "admin.meta": ("Administration", "Configure Lego", "Value lists, custom fields, lifecycle and transitions."),
    "admin.users": ("Administration", "Manage users & permissions", "Add, edit and deactivate users; change what the User role can do."),
    "admin.audit": ("Administration", "View audit details", "Full change history across the system."),
    "admin.archive": ("Administration", "Manage risk archive", "Browse archived risks; restore or permanently delete them."),
}
ALL_PERMISSIONS = frozenset(CATALOG)

# Defaults installed for the User role (admins can change them).
DEFAULT_USER_PERMISSIONS = ("risk.create", "risk.update", "risk.transition", "risk.archive")

# Admin power that can never be granted to the User role, so there is
# always a clear line between the two.
ADMIN_ONLY = frozenset({"admin.users", "admin.archive"})
