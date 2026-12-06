"""manage.py dump-sql: values must come back exactly, whatever tool or code page runs the script."""
from datetime import date, datetime

from app.db.dump import literal


def test_plain_values():
    assert literal(None) == "NULL"
    assert literal(True) == "1" and literal(False) == "0"
    assert literal(42) == "42"
    assert literal("O'Brien") == "N'O''Brien'"
    assert literal("") == "N''"
    assert literal(date(2026, 12, 31)) == "'2026-12-31'"
    assert literal(datetime(2026, 12, 6, 11, 3, 48, 463000)) == "'2026-12-06T11:03:48.463'"
    assert literal(b"\x01\xff") == "0x01ff"


def test_script_is_ascii_and_safe_for_sqlcmd():
    v = literal("Tier 1 · Critical\nGO\n$(x) \U0001F600")
    assert v.isascii()
    assert "\n" not in v and "$(" not in v
    assert v.startswith("(CAST(N'' AS NVARCHAR(MAX))+")
    assert "NCHAR(183)" in v and "NCHAR(10)" in v
    assert "NCHAR(55357)+NCHAR(56832)" in v     # beyond U+FFFF: a UTF-16 pair
