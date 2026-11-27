"""REST API — /api/v1. Thin: parse, call a service, return JSON."""
from __future__ import annotations

import csv
import io

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from fastapi.responses import StreamingResponse

from app.api import schemas as s
from app.api.deps import Services, principal, services
from app.core.context import utcnow
from app.core.errors import ValidationFailed, field_error
from app.security.principal import Principal
from app.services.risk_query import parse_filters

router = APIRouter(prefix="/api/v1")

KIND = {"categories", "severities", "statuses"}


def _filters(request: Request):
    qp = request.query_params
    return parse_filters(qp, qp.getlist)


# ── session ───────────────────────────────────────────────────────────────

@router.get("/me", tags=["session"])
def me(p: Principal = Depends(principal)):
    return {"user_id": p.user_id, "display_name": p.display_name, "roles": list(p.roles),
            "role": p.roles[0] if p.roles else None, "permissions": sorted(p.permissions)}


@router.get("/meta", tags=["metadata"], summary="All lookups + custom field definitions (drives the UI)")
def meta(svc: Services = Depends(services), p: Principal = Depends(principal)):
    lk = svc.meta.lookups().to_api()
    lk["roles"] = sorted(svc.settings.roles.keys())
    lk["permissions"] = sorted({perm for perms in svc.settings.roles.values() for perm in perms})
    lk["policy"] = svc.settings.policy.model_dump()
    lk["directory"] = svc.directory.status()
    return lk


# ── risks ─────────────────────────────────────────────────────────────────

@router.get("/risks", tags=["risks"], summary="Search risks",
            description="Filters: q, status, severity, category, application_id, tag, region, business_area, "
                        "owner, risk_owner, remediation_owner, open, overdue, due_within, due_from, due_to, "
                        "unassigned, mine, closed_within, attr.<field_key>. List params accept repeats or CSV. "
                        "sort: comma list, '-' for descending.")
def list_risks(request: Request, sort: str | None = None, page: int = 1,
               page_size: int = Query(50, le=500),
               svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.risks.list(p, _filters(request), sort=sort, page=page, page_size=page_size)


@router.get("/risks/export", tags=["risks"], summary="Export the filtered risk set (csv | xlsx)")
def export_risks(request: Request, format: str = "csv", sort: str | None = None,
                 columns: str | None = None,
                 svc: Services = Depends(services), p: Principal = Depends(principal)):
    rows = svc.risks.iter_all(p, _filters(request), sort=sort)
    lk = svc.meta.lookups()
    base = [("risk_key", "Risk ID"), ("title", "Title"), ("applications", "SWCIs"),
            ("category_code", "Category"), ("severity_code", "Severity"), ("status_code", "Status"),
            ("risk_owner", "Risk owner"), ("remediation_owner", "Remediation owner"), ("team", "Team"), ("due_date", "Due date"),
            ("days_to_due", "Days to due"), ("tags", "Tags"), ("source_ref", "Source"),
            ("remediation_plan", "Remediation plan"), ("description", "Description"),
            ("created_at", "Created"), ("updated_at", "Updated"), ("closed_at", "Closed")]
    custom = [("attr." + f.field_key, f.label) for f in lk.fields_for("risk") if f.active]
    cols = base + custom
    if columns:
        want = [c.strip() for c in columns.split(",") if c.strip()]
        by = dict(cols)
        cols = [(c, by[c]) for c in want if c in by]

    def cell(r, key):
        if key == "applications":
            return ", ".join(a["swci"] for a in r["applications"])
        if key == "tags":
            return ", ".join(r["tags"])
        if key == "team":
            return r["team"]["name"] if r.get("team") else ""
        if key.startswith("attr."):
            v = r["attributes"].get(key[5:])
            return ", ".join(v) if isinstance(v, list) else v
        return r.get(key)

    stamp = utcnow().strftime("%Y%m%d-%H%M")
    if format == "xlsx":
        from openpyxl import Workbook
        from openpyxl.styles import Font
        wb = Workbook()
        ws = wb.active
        ws.title = "Risks"
        ws.append([label for _, label in cols])
        for c in ws[1]:
            c.font = Font(bold=True)
        for r in rows:
            ws.append([cell(r, k) for k, _ in cols])
        ws.freeze_panes = "A2"
        buf = io.BytesIO()
        wb.save(buf)
        return Response(buf.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": 'attachment; filename="lego-risks-%s.xlsx"' % stamp})
    if format != "csv":
        raise ValidationFailed("Unknown export format.", [field_error("format", "csv or xlsx")])
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([label for _, label in cols])
    for r in rows:
        w.writerow([cell(r, k) for k, _ in cols])
    data = "﻿" + buf.getvalue()  # BOM so Excel opens UTF-8 correctly
    return StreamingResponse(iter([data]), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": 'attachment; filename="lego-risks-%s.csv"' % stamp})


# ── bulk import ───────────────────────────────────────────────────────────

@router.get("/imports/template", tags=["import"], summary="Excel template with dropdowns for lookups")
def import_template(svc: Services = Depends(services), p: Principal = Depends(principal)):
    from app.services.import_service import app_swcis, build_template
    data = build_template(svc.meta.lookups(), app_swcis(svc.db))
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="lego-risk-import-template.xlsx"'})


@router.post("/imports/parse", tags=["import"],
             summary="Upload .xlsx/.csv: returns rows, a suggested column mapping and a validated preview")
async def import_parse(file: UploadFile = File(...), svc: Services = Depends(services), p: Principal = Depends(principal)):
    data = await file.read()
    return svc.imports.parse(p, file.filename or "upload", data)


@router.post("/imports/validate", tags=["import"], summary="Re-run the preview with an adjusted mapping (no writes)")
def import_validate(body: s.ImportIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.imports.validate(p, body.data())


@router.post("/imports/commit", tags=["import"], summary="Import valid rows in one transaction and record history")
def import_commit(body: s.ImportIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.imports.commit(p, body.data())


@router.get("/imports", tags=["import"], summary="Import history")
def import_history(svc: Services = Depends(services), p: Principal = Depends(principal)):
    return {"items": svc.imports.history(p)}


@router.post("/risks", tags=["risks"], status_code=201)
def create_risk(body: s.RiskCreate, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.risks.create(p, body.data())


@router.post("/risks/bulk", tags=["risks"], summary="Apply one change to many risks (all-or-nothing)")
def bulk_update(body: s.BulkUpdate, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.risks.bulk_update(p, body.data())


@router.get("/risks/{risk_id}", tags=["risks"])
def get_risk(risk_id: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.risks.get(p, risk_id)


@router.patch("/risks/{risk_id}", tags=["risks"], summary="Partial update (requires version)")
def update_risk(risk_id: int, body: s.RiskUpdate, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.risks.update(p, risk_id, body.data())


@router.delete("/risks/{risk_id}", tags=["risks"], status_code=200,
               summary="Archive a risk (soft delete — admins can restore or purge)")
def archive_risk(risk_id: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.risks.archive(p, risk_id)


@router.get("/admin/archive/risks", tags=["admin"], summary="List archived risks")
def list_archived_risks(q: str | None = None, page: int = 1, page_size: int = Query(50, le=500),
                        svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.risks.list_archived(p, q=q, page=page, page_size=page_size)


@router.post("/admin/archive/risks/{risk_id}/restore", tags=["admin"], summary="Restore an archived risk")
def restore_archived_risk(risk_id: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.risks.restore(p, risk_id)


@router.delete("/admin/archive/risks/{risk_id}", tags=["admin"], status_code=204,
               summary="Permanently delete an archived risk")
def purge_archived_risk(risk_id: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    svc.risks.purge(p, risk_id)
    return Response(status_code=204)


@router.post("/risks/{risk_id}/transition", tags=["risks"], summary="Move through the lifecycle")
def transition(risk_id: int, body: s.Transition, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.risks.transition(p, risk_id, body.data())


@router.get("/risks/{risk_id}/history", tags=["risks"])
def risk_history(risk_id: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return {"items": svc.risks.history(p, risk_id)}


@router.get("/risks/{risk_id}/comments", tags=["risks"])
def risk_comments(risk_id: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return {"items": svc.risks.comments(p, risk_id)}


@router.post("/risks/{risk_id}/comments", tags=["risks"], status_code=201)
def add_comment(risk_id: int, body: s.Comment, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.risks.add_comment(p, risk_id, body.body)


@router.delete("/risks/{risk_id}/comments/{comment_id}", tags=["risks"], status_code=204,
               summary="Delete your own discussion comment (evidence notes cannot be removed)")
def delete_comment(risk_id: int, comment_id: int, svc: Services = Depends(services),
                   p: Principal = Depends(principal)):
    svc.risks.delete_comment(p, risk_id, comment_id)
    return Response(status_code=204)


# ── evidence (labeled links + file uploads) ───────────────────────────────

@router.get("/risks/{risk_id}/evidence", tags=["risks"], summary="List labeled links and uploaded files")
def list_evidence(risk_id: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return {"items": svc.evidence.list(p, risk_id)}


@router.post("/risks/{risk_id}/evidence/links", tags=["risks"], status_code=201,
             summary="Attach one or more labeled HTTP(S) links")
def add_evidence_links(risk_id: int, body: s.EvidenceLinksIn, svc: Services = Depends(services),
                       p: Principal = Depends(principal)):
    items = [{"label": x.label, "url": x.url} for x in body.links]
    return {"items": svc.evidence.add_links(p, risk_id, items)}


@router.post("/risks/{risk_id}/evidence/files", tags=["risks"], status_code=201,
             summary="Upload a file as evidence (pdf, images, office, zip, …)")
async def add_evidence_file(risk_id: int, file: UploadFile = File(...), label: str | None = Form(None),
                            svc: Services = Depends(services), p: Principal = Depends(principal)):
    data = await file.read()
    return svc.evidence.add_file(p, risk_id, filename=file.filename or "upload",
                                 content_type=file.content_type, data=data, label=label)


@router.get("/risks/{risk_id}/evidence/{evidence_id}/download", tags=["risks"],
            summary="Download an uploaded evidence file")
def download_evidence(risk_id: int, evidence_id: int, svc: Services = Depends(services),
                      p: Principal = Depends(principal)):
    from fastapi.responses import FileResponse
    path, name, ctype = svc.evidence.file_path(p, risk_id, evidence_id)
    return FileResponse(path, filename=name, media_type=ctype or "application/octet-stream")


@router.delete("/risks/{risk_id}/evidence/{evidence_id}", tags=["risks"], status_code=204,
               summary="Remove evidence you added (editors may also remove)")
def delete_evidence(risk_id: int, evidence_id: int, svc: Services = Depends(services),
                    p: Principal = Depends(principal)):
    svc.evidence.delete(p, risk_id, evidence_id)
    return Response(status_code=204)


# ── dashboard ─────────────────────────────────────────────────────────────

@router.get("/dashboard/summary", tags=["dashboard"],
            summary="Control Tower aggregates over the filtered set (same filters as /risks)")
def dashboard(request: Request, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.analytics.summary(p, _filters(request))


# ── applications ──────────────────────────────────────────────────────────

@router.get("/applications", tags=["applications"])
def list_apps(q: str | None = None, region: str | None = None, business_area: str | None = None,
              owner: str | None = None, stream: str | None = None, sort: str = "-open", page: int = 1,
              page_size: int = Query(100, le=500),
              svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.apps.list(p, q=q, region=region, business_area=business_area, owner=owner, stream=stream,
                         sort=sort, page=page, page_size=page_size)


@router.post("/applications/stream", tags=["applications"],
             summary="Put applications in a stream; optionally move their risks (unassigned | all | none)")
def assign_app_stream(body: s.AppStreamIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.apps.assign_stream(p, body.application_ids, body.stream_id, body.move_risks)


@router.post("/applications", tags=["applications"], status_code=201)
def create_app(body: s.ApplicationIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.apps.create(p, body.data())


@router.get("/applications/{app_id}", tags=["applications"])
def get_app(app_id: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.apps.get(p, app_id)


@router.get("/applications/{app_id}/overview", tags=["applications"], summary="Application 360")
def app_overview(app_id: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.apps.overview(p, app_id)


@router.patch("/applications/{app_id}", tags=["applications"])
def update_app(app_id: int, body: s.ApplicationIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.apps.update(p, app_id, body.data())


@router.get("/applications/{app_id}/history", tags=["applications"])
def app_history(app_id: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return {"items": svc.apps.history(p, app_id)}


# ── saved views ───────────────────────────────────────────────────────────

@router.get("/views", tags=["views"])
def list_views(surface: str = "risks", svc: Services = Depends(services), p: Principal = Depends(principal)):
    return {"items": svc.views.list(p, surface)}


@router.post("/views", tags=["views"], status_code=201)
def create_view(body: s.ViewIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.views.save(p, body.data())


@router.patch("/views/{view_id}", tags=["views"])
def update_view(view_id: int, body: s.ViewIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.views.save(p, body.data(), view_id)


@router.delete("/views/{view_id}", tags=["views"], status_code=204)
def delete_view(view_id: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    svc.views.delete(p, view_id)
    return Response(status_code=204)


# ── administration ────────────────────────────────────────────────────────

def _kind(kind: str) -> str:
    if kind not in KIND:
        raise ValidationFailed("Unknown lookup.", [field_error("kind", "one of %s" % ", ".join(sorted(KIND)))])
    return kind


@router.post("/admin/lookups/{kind}", tags=["admin"], status_code=201,
             summary="Create a category, severity or status (kind = categories | severities | statuses)")
def create_lookup(kind: str, body: s.LookupIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.meta.create_lookup(p, _kind(kind), body.data())


@router.patch("/admin/lookups/{kind}/{code}", tags=["admin"])
def update_lookup(kind: str, code: str, body: s.LookupIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.meta.update_lookup(p, _kind(kind), code, body.data())


@router.delete("/admin/lookups/{kind}/{code}", tags=["admin"], status_code=204)
def delete_lookup(kind: str, code: str, svc: Services = Depends(services), p: Principal = Depends(principal)):
    svc.meta.delete_lookup(p, _kind(kind), code)
    return Response(status_code=204)


@router.post("/admin/transitions", tags=["admin"], status_code=201)
def create_transition(body: s.TransitionIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.meta.create_transition(p, body.data())


@router.delete("/admin/transitions/{tid}", tags=["admin"], status_code=204)
def delete_transition(tid: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    svc.meta.delete_transition(p, tid)
    return Response(status_code=204)


@router.post("/admin/tags", tags=["admin"], status_code=201)
def create_tag(body: s.TagIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.meta.save_tag(p, body.data())


@router.patch("/admin/tags/{tag_id}", tags=["admin"])
def update_tag(tag_id: int, body: s.TagIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.meta.save_tag(p, body.data(), tag_id)


@router.delete("/admin/tags/{tag_id}", tags=["admin"], status_code=204)
def delete_tag(tag_id: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    svc.meta.delete_tag(p, tag_id)
    return Response(status_code=204)


@router.get("/initiatives", tags=["initiatives"], summary="List focused initiatives")
def list_initiatives(include_inactive: bool = False, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return {"items": svc.initiatives.list(p, include_inactive=include_inactive)}


@router.get("/initiatives/board", tags=["initiatives"], summary="Board: each initiative as a card with its open risks")
def initiatives_board(svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.initiatives.board(p)


@router.post("/initiatives", tags=["initiatives"], status_code=201)
def create_initiative(body: s.InitiativeIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.initiatives.create(p, body.data())


@router.get("/initiatives/{iid}", tags=["initiatives"])
def get_initiative(iid: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.initiatives.get(p, iid)


@router.get("/initiatives/{iid}/overview", tags=["initiatives"],
            summary="Progress: risk/app counts, status mix, blocked, linked risks")
def initiative_overview(iid: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.initiatives.overview(p, iid, svc.analytics)


@router.patch("/initiatives/{iid}", tags=["initiatives"])
def update_initiative(iid: int, body: s.InitiativeIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.initiatives.update(p, iid, body.data())


@router.delete("/initiatives/{iid}", tags=["initiatives"], status_code=204)
def delete_initiative(iid: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    svc.initiatives.delete(p, iid)
    return Response(status_code=204)


@router.post("/admin/fields", tags=["admin"], status_code=201, summary="Define a custom field")
def create_field(body: s.FieldIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.meta.create_field(p, body.data())


@router.patch("/admin/fields/{fid}", tags=["admin"])
def update_field(fid: int, body: s.FieldIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.meta.update_field(p, fid, body.data())


@router.post("/admin/snapshot", tags=["admin"], summary="Record today's risk snapshot (idempotent)")
def snapshot(svc: Services = Depends(services), p: Principal = Depends(principal)):
    p.require("admin.meta")
    return {"rows": svc.analytics.take_snapshot()}


@router.post("/admin/lookups/{kind}/reorder", tags=["admin"], status_code=204,
             summary="Set display order (severities: rank, highest first)")
def reorder_lookup(kind: str, body: s.ReorderIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    svc.meta.reorder_lookup(p, _kind(kind), body.codes or [])
    return Response(status_code=204)


# ── value lists ───────────────────────────────────────────────────────────

@router.post("/admin/lists", tags=["admin"], status_code=201, summary="Create a value list")
def create_list(body: s.ListIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.meta.save_list(p, body.data())


@router.patch("/admin/lists/{key}", tags=["admin"])
def update_list(key: str, body: s.ListIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.meta.save_list(p, body.data(), key)


@router.delete("/admin/lists/{key}", tags=["admin"], status_code=204)
def delete_list(key: str, svc: Services = Depends(services), p: Principal = Depends(principal)):
    svc.meta.delete_list(p, key)
    return Response(status_code=204)


@router.post("/admin/lists/{key}/items", tags=["admin"], status_code=201)
def add_list_item(key: str, body: s.ListItemIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.meta.save_list_item(p, key, body.data())


@router.patch("/admin/lists/{key}/items/{item_id}", tags=["admin"])
def update_list_item(key: str, item_id: int, body: s.ListItemIn, svc: Services = Depends(services),
                     p: Principal = Depends(principal)):
    return svc.meta.save_list_item(p, key, body.data(), item_id)


@router.delete("/admin/lists/{key}/items/{item_id}", tags=["admin"], status_code=204)
def delete_list_item(key: str, item_id: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    svc.meta.delete_list_item(p, key, item_id)
    return Response(status_code=204)


@router.post("/admin/lists/{key}/reorder", tags=["admin"], status_code=204)
def reorder_list(key: str, body: s.ReorderIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    svc.meta.reorder_list(p, key, body.ids or [])
    return Response(status_code=204)



# ── users & access ────────────────────────────────────────────────────────

@router.get("/users", tags=["users"], summary="Directory of active users (for owner pickers)")
def user_directory(svc: Services = Depends(services), p: Principal = Depends(principal)):
    return {"items": svc.users.directory()}


@router.get("/directory/people", tags=["directory"],
            summary="Search people (Active Directory when configured, else Lego users)")
def directory_people(q: str = "", limit: int = Query(25, ge=1, le=50),
                     svc: Services = Depends(services), p: Principal = Depends(principal)):
    return {"items": svc.directory.search(q, limit=limit), "status": svc.directory.status()}


@router.get("/directory/status", tags=["directory"], summary="Whether org directory / AD is connected")
def directory_status(svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.directory.status()


@router.get("/admin/users", tags=["users"])
def list_users(svc: Services = Depends(services), p: Principal = Depends(principal)):
    return {"items": svc.users.list(p)}


@router.post("/admin/users", tags=["users"], status_code=201, summary="Give someone access")
def create_user(body: s.UserIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.users.create(p, body.data())


@router.patch("/admin/users/{user_pk}", tags=["users"], summary="Change name, email, role or active")
def update_user(user_pk: int, body: s.UserIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.users.update(p, user_pk, body.data())


@router.delete("/admin/users/{user_pk}", tags=["users"], status_code=204)
def delete_user(user_pk: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    svc.users.delete(p, user_pk)
    return Response(status_code=204)


@router.get("/admin/roles", tags=["users"], summary="Roles, the permission catalogue and who holds what")
def get_roles(svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.users.roles(p)


@router.put("/admin/roles/user", tags=["users"], summary="Set what the User role may do (Admin is always everything)")
def set_user_role(body: s.RolePermsIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.users.set_user_permissions(p, body.permissions)



# ── reports ───────────────────────────────────────────────────────────────

@router.get("/reports/templates", tags=["reports"])
def list_report_templates(svc: Services = Depends(services), p: Principal = Depends(principal)):
    return {"items": svc.reports.list_templates(p)}


@router.get("/reports/templates/{template_id}/preview", tags=["reports"])
def preview_report(template_id: int, limit: int = Query(100, le=100),
                   svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.reports.preview(p, template_id, limit=limit)


@router.post("/reports/templates/{template_id}/email-preview", tags=["reports"])
def email_preview_report(template_id: int, body: s.ReportSendIn,
                         svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.reports.email_preview(p, template_id, body.email_groups)


@router.post("/reports/templates/{template_id}/send", tags=["reports"])
def send_report(template_id: int, body: s.ReportSendIn,
                svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.reports.send(p, template_id, email_groups=body.email_groups, dry_run=body.dry_run)


@router.get("/reports/schedules", tags=["reports"])
def list_report_schedules(svc: Services = Depends(services), p: Principal = Depends(principal)):
    return {"items": svc.reports.list_schedules(p)}


@router.post("/reports/schedules", tags=["reports"], status_code=201)
def create_report_schedule(body: s.ReportScheduleIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.reports.create_schedule(p, body.data())


@router.patch("/reports/schedules/{schedule_id}", tags=["reports"])
def patch_report_schedule(schedule_id: int, body: s.ReportScheduleIn,
                          svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.reports.update_schedule(p, schedule_id, body.data())


@router.delete("/reports/schedules/{schedule_id}", tags=["reports"], status_code=204)
def delete_report_schedule(schedule_id: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    svc.reports.delete_schedule(p, schedule_id)
    return Response(status_code=204)


@router.get("/reports/runs", tags=["reports"])
def list_report_runs(svc: Services = Depends(services), p: Principal = Depends(principal)):
    return {"items": svc.reports.recent_runs(p)}


# ── email groups (distribution lists) ─────────────────────────────────────

@router.get("/admin/email-groups", tags=["email-groups"])
def list_email_groups(svc: Services = Depends(services), p: Principal = Depends(principal)):
    return {"items": svc.email_groups.list(p)}


@router.post("/admin/email-groups", tags=["email-groups"], status_code=201)
def create_email_group(body: s.EmailGroupIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.email_groups.create(p, body.data())


@router.get("/admin/email-groups/{group_id}", tags=["email-groups"])
def get_email_group(group_id: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.email_groups.get(p, group_id)


@router.patch("/admin/email-groups/{group_id}", tags=["email-groups"])
def patch_email_group(group_id: int, body: s.EmailGroupIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.email_groups.update(p, group_id, body.data())


@router.delete("/admin/email-groups/{group_id}", tags=["email-groups"], status_code=204)
def delete_email_group(group_id: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    svc.email_groups.delete(p, group_id)
    return Response(status_code=204)


@router.post("/admin/email-groups/{group_id}/members", tags=["email-groups"], status_code=201)
def add_email_group_member(group_id: int, body: s.EmailGroupMemberIn, svc: Services = Depends(services),
                           p: Principal = Depends(principal)):
    return svc.email_groups.add_member(p, group_id, body.data())


@router.post("/admin/email-groups/{group_id}/members/bulk", tags=["email-groups"],
             summary="Paste many emails (one per line)")
def bulk_add_email_group_members(group_id: int, body: s.EmailGroupBulkIn, svc: Services = Depends(services),
                                 p: Principal = Depends(principal)):
    text = body.emails if body.emails is not None else body.text
    return svc.email_groups.add_emails_bulk(p, group_id, text or "")


@router.delete("/admin/email-groups/{group_id}/members/{member_id}", tags=["email-groups"], status_code=204)
def remove_email_group_member(group_id: int, member_id: int, svc: Services = Depends(services),
                              p: Principal = Depends(principal)):
    svc.email_groups.remove_member(p, group_id, member_id)
    return Response(status_code=204)


# ── notifications (reminders / escalations) ───────────────────────────────

@router.get("/admin/notifications/settings", tags=["notifications"])
def get_notify_settings(svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.notify.get_settings(p)


@router.patch("/admin/notifications/settings", tags=["notifications"])
def patch_notify_settings(body: s.NotifySettingsIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.notify.update_settings(p, body.data())


@router.get("/admin/notifications/rules", tags=["notifications"])
def list_notify_rules(svc: Services = Depends(services), p: Principal = Depends(principal)):
    return {"items": svc.notify.list_rules(p)}


@router.post("/admin/notifications/rules", tags=["notifications"], status_code=201)
def create_notify_rule(body: s.NotifyRuleIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.notify.create_rule(p, body.data())


@router.patch("/admin/notifications/rules/{rule_id}", tags=["notifications"])
def patch_notify_rule(rule_id: int, body: s.NotifyRuleIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.notify.update_rule(p, rule_id, body.data())


@router.delete("/admin/notifications/rules/{rule_id}", tags=["notifications"], status_code=204)
def delete_notify_rule(rule_id: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    svc.notify.delete_rule(p, rule_id)
    return Response(status_code=204)


@router.get("/admin/notifications/deliveries", tags=["notifications"])
def list_notify_deliveries(svc: Services = Depends(services), p: Principal = Depends(principal)):
    return {"items": svc.notify.recent_deliveries(p)}


@router.post("/admin/notifications/run", tags=["notifications"], summary="Evaluate rules now (dry-run by default)")
def run_notifications(body: s.NotifyRunIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    p.require("admin.meta")
    return svc.notify.run(dry_run=body.dry_run, force=body.force, actor=p.user_id)


# ── audit log ─────────────────────────────────────────────────────────────

def _audit_filters(request: Request) -> dict:
    qp = request.query_params

    def lst(k):
        return [x.strip() for v in qp.getlist(k) for x in v.split(",") if x.strip()]
    return {"q": qp.get("q"), "entity_type": lst("entity_type"), "entity_id": qp.get("entity_id"),
            "action": lst("action"), "actor": lst("actor"), "from": qp.get("from"), "to": qp.get("to")}


@router.get("/audit", tags=["audit"], summary="Search every change (filters: q, entity_type, entity_id, action, actor, from, to)")
def audit_search(request: Request, page: int = 1, page_size: int = Query(100, le=500),
                 svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.audit.search(p, _audit_filters(request), page, page_size)


@router.get("/audit/facets", tags=["audit"])
def audit_facets(svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.audit.facets(p)


@router.get("/audit/export", tags=["audit"], summary="Export the filtered audit log (csv | xlsx)")
def audit_export(request: Request, format: str = "csv", svc: Services = Depends(services), p: Principal = Depends(principal)):
    rows = svc.audit.all_rows(p, _audit_filters(request))
    head = ["When (UTC)", "Who", "Record type", "Record", "Action", "Field", "Old value", "New value", "Reason",
            "Client IP", "Correlation id"]

    def val(v):
        return ", ".join(map(str, v)) if isinstance(v, list) else ("" if v is None else str(v))
    lines = []
    for e in rows:
        changes = e["changes"] or [{"field": "", "old": None, "new": None}]
        for c in changes:  # one line per changed field: easy to filter in Excel
            lines.append([e["at"][:19].replace("T", " "), e["actor"], e["entity_kind"], e["entity_label"], e["action"],
                          c.get("field") or "", val(c.get("old")), val(c.get("new")), e["reason"] or "",
                          e["client_ip"] or "", e["correlation_id"] or ""])
    stamp = utcnow().strftime("%Y%m%d-%H%M")
    if format == "xlsx":
        from openpyxl import Workbook
        from openpyxl.styles import Font
        wb = Workbook()
        ws = wb.active
        ws.title = "Audit"
        ws.append(head)
        for c in ws[1]:
            c.font = Font(bold=True)
        for ln in lines:
            ws.append(ln)
        ws.freeze_panes = "A2"
        buf = io.BytesIO()
        wb.save(buf)
        return Response(buf.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": 'attachment; filename="lego-audit-%s.xlsx"' % stamp})
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(head)
    w.writerows(lines)
    return StreamingResponse(iter(["\ufeff" + out.getvalue()]), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": 'attachment; filename="lego-audit-%s.csv"' % stamp})



# ── teams ─────────────────────────────────────────────────────────────────

@router.get("/teams", tags=["teams"], summary="Active teams (for pickers) and the caller's own team ids")
def team_directory(svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.teams.directory(p)


@router.get("/admin/teams", tags=["teams"])
def list_teams(svc: Services = Depends(services), p: Principal = Depends(principal)):
    return {"items": svc.teams.list(p)}


@router.post("/admin/teams", tags=["teams"], status_code=201)
def create_team(body: s.TeamIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.teams.create(p, body.data())


@router.patch("/admin/teams/{tid}", tags=["teams"])
def update_team(tid: int, body: s.TeamIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.teams.update(p, tid, body.data())


@router.delete("/admin/teams/{tid}", tags=["teams"], status_code=204)
def delete_team(tid: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    svc.teams.delete(p, tid)
    return Response(status_code=204)


@router.post("/admin/teams/{tid}/members", tags=["teams"])
@router.post("/streams/{tid}/members", tags=["teams"],
             summary="Add or re-role a stream member (admins; stream leads: members + risk leads; risk leads: members). "
                     "Unknown users are created as plain users when display_name is given.")
def add_team_member(tid: int, body: s.TeamMemberIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.teams.add_member(p, tid, body.user_id, body.role, body.display_name, body.email)


@router.delete("/admin/teams/{tid}/members/{user_id}", tags=["teams"])
@router.delete("/streams/{tid}/members/{user_id}", tags=["teams"], summary="Remove a stream member (same rules as adding)")
def remove_team_member(tid: int, user_id: str, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.teams.remove_member(p, tid, user_id)


# ── short links ───────────────────────────────────────────────────────────

@router.get("/risks/key/{risk_key}", tags=["risks"], summary="Resolve a risk key (RSK-00012) for short share links")
def risk_by_key(risk_key: str, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.risks.get_by_key(p, risk_key)


# ── my work, inbox, follows ───────────────────────────────────────────────

@router.get("/me/work", tags=["session"], summary="Everything waiting on me: due, team queue, approvals, inbox")
def my_work(svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.work.my_work(p)


@router.get("/inbox", tags=["inbox"], summary="My notifications, newest first")
def inbox(unread: bool = False, limit: int = Query(50, ge=1, le=200),
          svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.inbox.list(p, unread_only=unread, limit=limit)


@router.get("/inbox/count", tags=["inbox"], summary="Unread count (cheap; polled by the header bell)")
def inbox_count(svc: Services = Depends(services), p: Principal = Depends(principal)):
    return {"unread": svc.inbox.unread_count(p)}


@router.post("/inbox/read", tags=["inbox"], summary="Mark items read: by ids, by risk, or all")
def inbox_read(body: s.InboxRead, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return {"marked": svc.inbox.mark_read(p, ids=body.ids, risk_id=body.risk_id)}


@router.get("/risks/{risk_id}/follow", tags=["inbox"])
def follow_state(risk_id: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    svc.risks.get(p, risk_id)   # visibility
    return svc.inbox.state(p, risk_id)


@router.post("/risks/{risk_id}/follow", tags=["inbox"], summary="Follow a risk (get its changes in your inbox)")
def follow(risk_id: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    svc.risks.get(p, risk_id)
    return svc.inbox.follow(p, risk_id, True)


@router.delete("/risks/{risk_id}/follow", tags=["inbox"], summary="Stop following a risk")
def unfollow(risk_id: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    svc.risks.get(p, risk_id)
    return svc.inbox.follow(p, risk_id, False)


# ── approvals (four-eyes) ─────────────────────────────────────────────────

@router.get("/risks/{risk_id}/approvers", tags=["approvals"], summary="Who may approve a move to this status")
def approvers(risk_id: int, to_status: str, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.approvals.approvers_for(p, risk_id, to_status)


@router.get("/risks/{risk_id}/approvals", tags=["approvals"], summary="Approval requests for a risk")
def risk_approvals(risk_id: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.approvals.for_risk(p, risk_id)


@router.post("/approvals/{approval_id}/approve", tags=["approvals"])
def approve(approval_id: int, body: s.Decision, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.approvals.approve(p, approval_id, body.note)


@router.post("/approvals/{approval_id}/reject", tags=["approvals"])
def reject(approval_id: int, body: s.Decision, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.approvals.reject(p, approval_id, body.note)


@router.post("/approvals/{approval_id}/cancel", tags=["approvals"])
def cancel_approval(approval_id: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.approvals.cancel(p, approval_id)


@router.post("/admin/expire-acceptances", tags=["admin"], summary="Send lapsed acceptances back for review now")
def expire_now(svc: Services = Depends(services), p: Principal = Depends(principal)):
    p.require("admin.meta")
    return {"expired": svc.approvals.expire_due()}


@router.get("/teams/overview", tags=["teams"], summary="Teams view: queue health per team (on risks you can see)")
def teams_overview(svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.teams.overview(p)


@router.get("/teams/{tid}/workload", tags=["teams"], summary="Team members' load and the unassigned queue size")
def team_workload(tid: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.teams.workload(p, tid)
