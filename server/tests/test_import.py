import io

from openpyxl import Workbook, load_workbook

from app.services.import_service import parse_date
from tests.conftest import as_user


def _csv(text: str):
    return {"file": ("risks.csv", text.encode("utf-8"), "text/csv")}


def _xlsx(rows):
    wb = Workbook()
    ws = wb.active
    ws.title = "Risks"
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return {"file": ("risks.xlsx", buf.getvalue(), "application/octet-stream")}


def test_parse_suggests_mapping_and_previews(sclient):
    text = ("Risk title;SWCI;Category;Rating;Assignee;Target date;Regulation;Environments;Junk\n"
            "Stale certs;SWCI-1001;Cybersecurity;High;b.lee;31/12/2026;;prod, uat;x\n"
            "Bad row;SWCI-9999;Nope;High;;not-a-date;;;\n")
    r = sclient.post("/api/v1/imports/parse", files=_csv(text))
    assert r.status_code == 200, r.text
    d = r.json()
    m = d["mapping"]
    assert m["Risk title"] == "title" and m["SWCI"] == "applications" and m["Rating"] == "severity_code"
    assert m["Assignee"] == "remediation_owner" and m["Target date"] == "due_date"
    assert m["Environments"] == "attr.environments" and m["Junk"] == ""
    assert d["summary"] == {"total": 2, "create": 1, "update": 0, "duplicate": 0, "unchanged": 0, "error": 1}
    bad = d["results"][1]
    assert {e["field"] for e in bad["errors"]} >= {"application_ids", "category_code", "due_date"}
    # preview wrote nothing
    assert sclient.get("/api/v1/risks?q=Stale certs").json()["total"] == 0


def test_commit_creates_valid_rows_and_records_history(sclient):
    d = sclient.post("/api/v1/imports/parse", files=_xlsx([
        ["Title", "SWCI", "Category", "Severity", "Tags", "Due date", "Customer impacting"],
        ["Imported A", "SWCI-1002, SWCI-1003", "OPS", "medium", "Audit, mandatory", "2027-02-01", "yes"],
        ["Imported B", "swci-1004", "Technology debt", "LOW", "", "", ""],
        ["", "SWCI-1004", "OPS", "LOW", "", "", ""],
    ])).json()
    assert d["summary"]["create"] == 2 and d["summary"]["error"] == 1
    body = {k: d[k] for k in ("filename", "headers", "rows", "mapping")}
    c = sclient.post("/api/v1/imports/commit", json=body).json()
    assert c["summary"]["create"] == 2 and c["batch_id"]
    a = next(r for r in c["results"] if r["title"] == "Imported A")
    risk = sclient.get("/api/v1/risks/%d" % a["risk_id"]).json()
    assert [x["swci"] for x in risk["applications"]] == ["SWCI-1002", "SWCI-1003"]
    assert sorted(risk["tags"]) == ["audit", "mandatory"]
    assert risk["attributes"]["customer_impact"] is True and risk["due_date"] == "2027-02-01"
    hist = sclient.get("/api/v1/imports").json()["items"][0]
    assert hist["created"] == 2 and hist["failed"] == 1 and hist["errors"][0]["row"] == 4


def test_duplicates_in_db_and_in_file(sclient):
    existing = sclient.get("/api/v1/risks?page_size=1").json()["items"][0]
    swci = existing["applications"][0]["swci"]
    text = ("Title,SWCI,Category,Severity\n"
            "%s,%s,OPS,LOW\nNew one,%s,OPS,LOW\nnew ONE,%s,OPS,LOW\n" % (existing["title"].upper(), swci, swci, swci))
    d = sclient.post("/api/v1/imports/parse", files=_csv(text)).json()
    acts = [r["action"] for r in d["results"]]
    assert acts == ["duplicate", "create", "duplicate"]
    assert d["results"][0]["duplicate_of"] == existing["risk_key"]
    # duplicate_mode=update turns the DB duplicate into an update
    body = {k: d[k] for k in ("filename", "headers", "rows", "mapping")}
    v = sclient.post("/api/v1/imports/validate", json=dict(body, duplicate_mode="update")).json()
    assert [r["action"] for r in v["results"]][0] in ("update", "unchanged")


def test_round_trip_update_by_risk_id(sclient):
    r = sclient.get("/api/v1/risks?open=true&page_size=1").json()["items"][0]
    text = "Risk ID,Remediation owner,Severity\n%s,new.owner,Critical\nRSK-99999,x,Low\n" % r["risk_key"]
    d = sclient.post("/api/v1/imports/parse", files=_csv(text)).json()
    assert [x["action"] for x in d["results"]] == ["update", "error"]
    body = {k: d[k] for k in ("filename", "headers", "rows", "mapping")}
    sclient.post("/api/v1/imports/commit", json=body)
    after = sclient.get("/api/v1/risks/%d" % r["id"]).json()
    assert after["remediation_owner"] == "new.owner" and after["severity_code"] == "CRITICAL"
    hist = sclient.get("/api/v1/risks/%d/history" % r["id"]).json()["items"]
    assert hist[0]["reason"].startswith("Bulk import")


def test_requires_mapping_and_permission(sclient):
    r = sclient.post("/api/v1/imports/parse", files=_csv("Foo,Bar\n1,2\n"))
    assert r.status_code == 200 and "Map the required columns" in r.json()["mapping_error"]
    d = r.json()
    c = sclient.post("/api/v1/imports/commit", json={k: d[k] for k in ("filename", "headers", "rows", "mapping")})
    assert c.status_code == 422
    r = sclient.post("/api/v1/imports/parse", headers=as_user("ro", ["read_only"]),
                     files=_csv("Title,SWCI,Category,Severity\nx,SWCI-1001,OPS,LOW\n"))
    assert r.status_code == 403
    assert sclient.post("/api/v1/imports/parse", files={"file": ("x.pdf", b"%PDF", "application/pdf")}).status_code == 422


def test_template_has_dropdowns(sclient):
    r = sclient.get("/api/v1/imports/template")
    assert r.status_code == 200
    wb = load_workbook(io.BytesIO(r.content))
    assert wb.sheetnames == ["Risks", "Lists", "How to"]
    headers = [c.value for c in wb["Risks"][1]]
    assert headers[:4] == ["Title", "SWCI", "Category", "Severity"] and "CVSS score" in headers
    assert wb["Risks"].data_validations.dataValidation


def test_parse_date_formats():
    assert parse_date("2026-12-31") == "2026-12-31"
    assert parse_date("31/12/2026") == "2026-12-31"
    assert parse_date("31-Dec-2026") == "2026-12-31"


def test_pasted_tsv_keeps_commas_inside_cells(sclient):
    text = "Title\tSWCI\tCategory\tSeverity\tTags\nA, with comma\tSWCI-1001\tOPS\tLOW\tAudit, Compliance\n"
    d = sclient.post("/api/v1/imports/parse", files={"file": ("pasted.tsv", text.encode(), "text/plain")}).json()
    assert d["headers"] == ["Title", "SWCI", "Category", "Severity", "Tags"]
    assert d["summary"]["create"] == 1
