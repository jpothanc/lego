"""${key} in the database connection: env file, then passwords.properties, then app.yaml."""
import pytest

from app.core.settings import load_settings


def _yaml(tmp_path, body, *, props=None, name="passwords.properties"):
    cfg = tmp_path / "config"
    cfg.mkdir()
    (cfg / "app.yaml").write_text(body, encoding="utf-8")
    if props is not None:
        (cfg / name).write_text(props, encoding="utf-8")
    return cfg


def _load(cfg, monkeypatch):
    monkeypatch.delenv("LEGO_DB_URL", raising=False)
    monkeypatch.delenv("LEGO_PROPERTIES_FILE", raising=False)
    return load_settings(cfg)


def test_env_file_wins_when_it_exists(tmp_path, monkeypatch):
    cfg = _yaml(tmp_path, """
database:
  connection_string: "PWD=${lego.password};"
""", props="lego.password=from-file\n")
    envf = tmp_path / "from-env.properties"
    envf.write_text("lego.password=from-env\n", encoding="utf-8")
    monkeypatch.delenv("LEGO_DB_URL", raising=False)
    monkeypatch.setenv("LEGO_PROPERTIES_FILE", str(envf))
    url = load_settings(cfg).database.url
    assert "from-env" in url
    assert "from-file" not in url


def test_missing_env_file_uses_passwords_properties(tmp_path, monkeypatch):
    cfg = _yaml(tmp_path, """
database:
  connection_string: "PWD=${lego.password};"
""", props="lego.password=from-file\n")
    monkeypatch.delenv("LEGO_DB_URL", raising=False)
    monkeypatch.setenv("LEGO_PROPERTIES_FILE", str(tmp_path / "missing.properties"))
    assert "from-file" in load_settings(cfg).database.url


def test_yaml_path_when_the_file_exists(tmp_path, monkeypatch):
    cfg = _yaml(tmp_path, """
database:
  connection_string: "PWD=${lego.password};"
  password_properties_file: "cds.password.properties"
""", props="lego.password=from-default\n")
    (cfg / "cds.password.properties").write_text("lego.password=from-cds\n", encoding="utf-8")
    assert "from-cds" in _load(cfg, monkeypatch).database.url


def test_missing_yaml_path_uses_the_file_beside_app_yaml(tmp_path, monkeypatch):
    cfg = _yaml(tmp_path, """
database:
  connection_string: "PWD=${lego.password};"
  password_properties_file: "/no/such/cds.password.properties"
""", props="lego.password=beside\n")
    assert "beside" in _load(cfg, monkeypatch).database.url


def test_password_properties_singular_name(tmp_path, monkeypatch):
    cfg = _yaml(tmp_path, """
database:
  connection_string: "PWD=${lego.password};"
""", props="lego.password=singular\n", name="password.properties")
    assert "singular" in _load(cfg, monkeypatch).database.url


def test_plain_password_in_app_yaml_when_no_file(tmp_path, monkeypatch):
    cfg = _yaml(tmp_path, """
database:
  connection_string: "PWD=literal-secret;"
""")
    assert "literal-secret" in _load(cfg, monkeypatch).database.url


def test_alias_with_no_file_is_an_error(tmp_path, monkeypatch):
    cfg = _yaml(tmp_path, """
database:
  connection_string: "PWD=${lego.password};"
""")
    with pytest.raises(ValueError, match="no passwords file"):
        _load(cfg, monkeypatch)
