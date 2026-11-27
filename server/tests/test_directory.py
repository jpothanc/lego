from tests.conftest import as_user


def test_directory_status_and_local_search(client):
    st = client.get("/api/v1/directory/status").json()
    assert "provider" in st and "configured" in st

    meta = client.get("/api/v1/meta").json()
    assert "directory" in meta

    # Seeded / bootstrap admin is searchable locally even when LDAP is not connected
    hits = client.get("/api/v1/directory/people", params={"q": "dev"}).json()["items"]
    assert any(h["user_id"] == "dev.admin" for h in hits)
    assert all("display_name" in h and "source" in h for h in hits)


def test_directory_requires_auth_modes_still_work(client):
    # Impersonation still reaches directory
    h = as_user("dev.admin", ["admin"])
    r = client.get("/api/v1/directory/people", params={"q": "admin"}, headers=h)
    assert r.status_code == 200
