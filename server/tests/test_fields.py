import pytest

from app.core.errors import ValidationFailed
from app.domain.fields import FieldDef, validate_attributes, validate_definition


def fd(key, dtype, **kw):
    return FieldDef(id=1, entity="risk", field_key=key, label=key.title(), data_type=dtype, **kw)


def test_coerces_each_type():
    defs = [fd("n", "number", validation={"min": 0, "max": 10}), fd("d", "date"), fd("b", "boolean"),
            fd("u", "url"), fd("s", "dropdown", options=[{"value": "A"}, {"value": "B"}]),
            fd("m", "multiselect", options=[{"value": "x"}, {"value": "y"}])]
    out = validate_attributes(defs, {"n": "7.5", "d": "2026-01-02T00:00", "b": "yes", "u": "https://x.io/a",
                                     "s": "B", "m": "x, y, x"})
    assert out == {"n": 7.5, "d": "2026-01-02", "b": True, "u": "https://x.io/a", "s": "B", "m": ["x", "y"]}


def test_collects_all_errors_and_rejects_unknown_keys():
    defs = [fd("n", "number", validation={"max": 10}), fd("req", "text", required=True)]
    with pytest.raises(ValidationFailed) as ei:
        validate_attributes(defs, {"n": 11, "typo": 1})
    fields = {e["field"] for e in ei.value.details}
    assert fields == {"attributes.n", "attributes.typo", "attributes.req"}


def test_category_applicability():
    defs = [fd("cve", "text", categories=["CYBER"], required=True)]
    assert validate_attributes(defs, {}, category_code="OPS") == {}
    with pytest.raises(ValidationFailed):
        validate_attributes(defs, {}, category_code="CYBER")
    with pytest.raises(ValidationFailed):
        validate_attributes(defs, {"cve": "x"}, category_code="OPS")


def test_partial_keeps_existing_and_empty_clears():
    defs = [fd("a", "text"), fd("b", "text")]
    out = validate_attributes(defs, {"b": ""}, existing={"a": "1", "b": "2"}, partial=True)
    assert out == {"a": "1"}


def test_regex_and_defaults():
    defs = [fd("cve", "text", validation={"regex": r"CVE-\d{4}-\d+"}), fd("flag", "boolean", default_value=False)]
    assert validate_attributes(defs, {}, apply_defaults=True) == {"flag": False}
    with pytest.raises(ValidationFailed):
        validate_attributes(defs, {"cve": "nope"})


def test_definition_validation():
    errs = validate_definition({"entity": "risk", "key": "Bad Key", "label": "", "data_type": "dropdown",
                                "options": [], "validation": {"regex": "("}, "categories": ["NOPE"]},
                               existing_keys=set(), category_codes={"CYBER"})
    assert {e["field"] for e in errs} == {"key", "label", "options", "validation.regex", "categories"}
