"""System value lists and their defaults. Used by the migration and the seed."""
from __future__ import annotations

from sqlalchemy import func, insert, select

from app.db.tables import application, value_list, value_list_item

# list_key -> (label, description, strict, default items [(value, label, color)])
SYSTEM_LISTS = {
    "criticality": ("Application criticality", "Business criticality tier of an application", True, [
        ("tier1", "Tier 1 · Critical", "#e60000"), ("tier2", "Tier 2 · High", "#f97316"),
        ("tier3", "Tier 3 · Medium", "#eab308"), ("tier4", "Tier 4 · Low", "#22c55e")]),
    "app_lifecycle": ("Application lifecycle", "Where an application is in its life", True, [
        ("active", "Active", "#22c55e"), ("planned", "Planned", "#3b82f6"),
        ("sunset", "Sunset", "#f97316"), ("retired", "Retired", "#9ca3af")]),
    "region": ("Region", "Regions applications belong to", False, []),
    "business_area": ("Business area", "Business areas served by applications", False, []),
    "engineering_team": ("Engineering team", "Teams that build and run applications", False, []),
    "crew": ("Crew", "Crews that own groups of applications", False, []),
    # Risk scoring scales. Values 1-5 are fixed (they drive the maths); rename
    # labels and colours freely under Administration > Value lists.
    "likelihood": ("Likelihood scale", "How likely the risk is to materialise (1-5)", True, [
        ("1", "1 · Rare", "#22c55e"), ("2", "2 · Unlikely", "#84cc16"), ("3", "3 · Possible", "#eab308"),
        ("4", "4 · Likely", "#f97316"), ("5", "5 · Almost certain", "#e60000")]),
    "impact": ("Impact scale", "How bad it would be if it happened (1-5)", True, [
        ("1", "1 · Minimal", "#22c55e"), ("2", "2 · Minor", "#84cc16"), ("3", "3 · Moderate", "#eab308"),
        ("4", "4 · Major", "#f97316"), ("5", "5 · Severe", "#e60000")]),
}

# list_key -> application column whose values it governs
LIST_COLUMNS = {
    "criticality": "criticality",
    "app_lifecycle": "lifecycle",
    "region": "region",
    "business_area": "business_area",
    "engineering_team": "engineering_team",
    "crew": "crew",
}


def _has_column(conn, table: str, column: str) -> bool:
    from sqlalchemy import inspect
    schema = (conn.get_execution_options().get("schema_translate_map") or {}).get(None)
    try:
        return any(c["name"] == column for c in inspect(conn).get_columns(table, schema=schema))
    except Exception:  # noqa: BLE001 - table not there yet
        return False


def install_system_lists(conn) -> None:
    """Create any missing system list, with defaults plus distinct values already
    used in the application registry (so nothing in use is left off a list)."""
    have = {r[0] for r in conn.execute(select(value_list.c.list_key))}
    for key, (label, desc, strict, items) in SYSTEM_LISTS.items():
        if key in have:
            continue
        # Migration 0003 runs this before later columns exist; 0018 adds the crew list itself.
        if key == "crew" and not _has_column(conn, "application", "crew"):
            continue
        conn.execute(insert(value_list).values(list_key=key, label=label, description=desc, strict=strict, system=True))
        rows = [{"list_key": key, "value": v, "label": l, "color": c, "sort_order": i * 10, "active": True}
                for i, (v, l, c) in enumerate(items)]
        known = {r["value"] for r in rows}
        if key not in LIST_COLUMNS:   # not backed by an application column
            if rows:
                conn.execute(insert(value_list_item), rows)
            continue
        col = application.c[LIST_COLUMNS[key]]
        used = sorted(r[0] for r in conn.execute(select(col).where(col.isnot(None)).distinct()) if r[0])
        for v in used:
            if v not in known:
                rows.append({"list_key": key, "value": v, "label": v, "color": None,
                             "sort_order": (len(rows) + 1) * 10, "active": True})
        if rows:
            conn.execute(insert(value_list_item), rows)


def backfill_used_values(conn) -> int:
    """Add values used in the registry but missing from their list (inactive
    values stay inactive). Returns the number of items added."""
    added = 0
    for key, colname in LIST_COLUMNS.items():
        if not conn.execute(select(value_list.c.list_key).where(value_list.c.list_key == key)).first():
            continue
        known = {r[0] for r in conn.execute(select(value_list_item.c.value).where(value_list_item.c.list_key == key))}
        top = conn.execute(select(func.coalesce(func.max(value_list_item.c.sort_order), 0))
                           .where(value_list_item.c.list_key == key)).scalar() or 0
        col = application.c[colname]
        for v in sorted(r[0] for r in conn.execute(select(col).where(col.isnot(None)).distinct()) if r[0]):
            if v not in known:
                top += 10
                conn.execute(insert(value_list_item).values(list_key=key, value=v, label=v, sort_order=top, active=True))
                added += 1
    return added
