"""REST API — /api/v1. Thin: parse, call a service, return JSON."""
from __future__ import annotations

import csv
import io
from datetime import date
from typing import Optional

from fastapi.responses import JSONResponse
from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from fastapi.responses import StreamingResponse
from app.services import live

from app.api import schemas as s
from app.api.deps import Services, principal, services
from app.core.context import utcnow
from app.core.errors import ValidationFailed, field_error
from app.security.principal import Principal
from app.services import streams
from app.services.risk_query import parse_filters

router = APIRouter(prefix="/api/v1")

KIND = {"categories", "severities", "statuses"}


def _filters(request: Request):
    qp = request.query_params
    return parse_filters(qp, qp.getlist)


# ── sign-in (password sign-in, Administration > Settings) ────────────────

def _client(request: Request):
    fwd = request.headers.get("x-forwarded-for")
    return (fwd.split(",")[0].strip() if fwd else request.client.host if request.client else None), request.headers.get("user-agent")


def _secure(request: Request) -> bool:
    return request.url.scheme == "https" or request.headers.get("x-forwarded-proto", "").lower() == "https"


def _signed_in(request: Request, svc: Services, out: dict, token: str | None) -> JSONResponse:
    res = JSONResponse(out)
    if token:
        res.set_cookie("lego_session", token, max_age=svc.settings.auth.session_hours * 3600, httponly=True,
                       samesite="lax", secure=_secure(request), path="/")
    return res


@router.get("/auth/status", tags=["session"], summary="Whether password sign-in is on, the password rules, and who is signed in")
def auth_status(request: Request, svc: Services = Depends(services)):
    svc.config.refresh(30)
    return svc.auth.status(request.headers)


@router.post("/auth/login", tags=["session"], summary="Sign in with a login name and password; the first time, asks to choose one")
def auth_login(body: s.LoginIn, request: Request, svc: Services = Depends(services)):
    svc.config.refresh(30)
    out, tok = svc.auth.login(body.data(), *_client(request))
    return _signed_in(request, svc, out, tok)


@router.post("/auth/password", tags=["session"], summary="Choose a password: first sign-in, or after an admin reset it")
def auth_set_password(body: s.SetPasswordIn, request: Request, svc: Services = Depends(services)):
    svc.config.refresh(30)
    out, tok = svc.auth.set_password(body.data(), *_client(request))
    return _signed_in(request, svc, out, tok)


@router.post("/auth/logout", tags=["session"], status_code=204)
def auth_logout(request: Request, svc: Services = Depends(services)):
    svc.auth.logout(request.headers)
    res = Response(status_code=204)
    res.delete_cookie("lego_session", path="/")
    return res


@router.post("/auth/change-password", tags=["session"], summary="Change your own password")
def auth_change_password(body: s.ChangePasswordIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.auth.change_password(p, body.data())


@router.post("/auth/view-as", tags=["session"], summary="Admins: start (or end, without user_id) viewing Lego as someone, read-only. Audited")
def view_as_start(request: Request, body: s.ViewAsIn, svc: Services = Depends(services)):
    return svc.users.start_view_as(request.headers, body.user_id)


@router.post("/admin/users/{user_pk}/reset-password", tags=["users"], summary="Clear a password: they choose a new one at their next sign-in")
def reset_password(user_pk: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    svc.users.guard(p, user_pk)         # Admins, or a stream admin for their streams' people
    return svc.auth.reset(p, user_pk)


# ── session ───────────────────────────────────────────────────────────────

@router.get("/me", tags=["session"])
def me(svc: Services = Depends(services), p: Principal = Depends(principal)):
    with svc.db.read() as conn:
        mine = [] if p.restricted else streams.choices(conn, p)
        admin_of = [] if p.restricted else sorted(streams.administered(conn, p))
    return {"admin_of": admin_of, "streams": mine, "stream": p.stream if any(x["id"] == p.stream for x in mine) else None,
            "sees_all_streams": p.can("risk.read_all") or p.can("admin.meta"), "can_report": svc.reports.can_send(p),
            "view_as": svc.users.view_as(p), "crews": svc.crews.of(p), "sees_crews": svc.crews.sees_any(p), "features": svc.settings.features.model_dump(), **svc.prio.roles(p), "can_rank": svc.scores.can_rank(p), "mail": svc.mailer.flags(),
            "user_id": p.user_id, "display_name": p.display_name, "roles": list(p.roles), "viewed_by": p.viewed_by, "can_act_as": list(p.can_act_as or p.roles), "signed_in_with_password": svc.settings.auth.passwords,
            "support": svc.settings.support.url, "role": p.roles[0] if p.roles else None, "permissions": sorted(p.permissions)}


@router.get("/meta", tags=["metadata"], summary="All lookups + custom field definitions (drives the UI)")
def meta(svc: Services = Depends(services), p: Principal = Depends(principal)):
    lk = svc.meta.lookups().to_api()
    if p.restricted:     # the UI needs the shape, not the contents
        return {**{k: {} if isinstance(v, dict) else [] for k, v in lk.items()}, "roles": [], "permissions": [],
                "policy": svc.settings.policy.model_dump()}
    if not streams.everything(p):
        with svc.db.read() as conn:
            own = streams.ids(conn, p)
        lk["teams"] = [t for t in lk["teams"] if t["id"] in own]
        lk["initiatives"] = [i for i in lk["initiatives"] if i["stream_id"] is None or i["stream_id"] in own]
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
    from urllib.parse import quote
    data, name, ctype = svc.evidence.file(p, risk_id, evidence_id)
    return Response(data, media_type=ctype or "application/octet-stream",
                    headers={"Content-Disposition": "attachment; filename*=utf-8''" + quote(name), "X-Content-Type-Options": "nosniff"})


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
def list_initiatives(include_inactive: bool = False, archived: bool = False,
                     svc: Services = Depends(services), p: Principal = Depends(principal)):
    return {"items": svc.initiatives.list(p, include_inactive=include_inactive, archived=archived)}


@router.get("/initiatives/board", tags=["initiatives"], summary="Board: each initiative as a card with its open risks")
def initiatives_board(request: Request, archived: bool = False, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.fast.send(request, p, lambda: svc.initiatives.board(p, archived=archived))


@router.post("/initiatives", tags=["initiatives"], status_code=201)
def create_initiative(body: s.InitiativeIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.initiatives.create(p, body.data())


@router.get("/initiatives/{iid}/card", tags=["initiatives"], summary="A board card opened: its SWCIs, crews and overdue rows")
def initiative_card(iid: int, request: Request, svc: Services = Depends(services), p: Principal = Depends(principal)):
    svc.initiatives.get(p, iid)     # 404 unless the caller may see it
    def build():
        cl = svc.crews.list(p)
        return svc.explorer.card(p, iid, cl["items"], cl["manage_streams"])
    return svc.fast.send(request, p, build)


@router.put("/initiatives/order", tags=["initiatives"], summary="Rearrange the initiative board (risk leads)")
def reorder_initiatives(body: s.ReorderIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.initiatives.reorder(p, body.ids or [])


@router.post("/initiatives/{iid}/clone", tags=["initiatives"], status_code=201,
             summary="Clone settings and columns; with_data also copies the rows, not started")
def clone_initiative(iid: int, body: s.InitiativeIn | None = None, svc: Services = Depends(services),
                     p: Principal = Depends(principal)):
    return svc.initiatives.clone(p, iid, body.data() if body else {})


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


@router.post("/initiatives/email/draft", tags=["initiatives"], summary="The email that assigning it would send")
def draft_initiative_email(body: s.InitiativeIn, id: int | None = None, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.mailer.draft_initiative(p, dict(body.data(), id=id))


@router.post("/initiatives/{iid}/email/preview", tags=["initiatives"])
def preview_initiative_email(iid: int, body: s.WorkEmail, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.mailer.initiative(p, iid, body.data(), send=False)


@router.post("/initiatives/{iid}/email/send", tags=["initiatives"])
def send_initiative_email(iid: int, body: s.WorkEmail, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.mailer.initiative(p, iid, body.data(), send=True)


@router.post("/initiatives/{iid}/complete", tags=["initiatives"], summary="Mark complete when every row and SWCI task is done")
def complete_initiative(iid: int, body: s.InitiativeIn | None = None, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.initiatives.complete(p, iid, body.data() if body else {})


@router.post("/initiatives/{iid}/reopen", tags=["initiatives"], summary="Reopen a completed initiative (leads/admins)")
def reopen_initiative(iid: int, body: s.InitiativeIn | None = None, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.initiatives.reopen(p, iid, body.data() if body else {})


@router.get("/risk-members", tags=["initiatives"], summary="Active Risk team people for assignee pickers")
def list_risk_members(stream_id: int | None = None, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return {"items": svc.users.risk_members(p, stream_id)}


@router.delete("/initiatives/{iid}", tags=["initiatives"],
               summary="Archive an initiative (soft delete — restore or purge later)")
def archive_initiative(iid: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.initiatives.archive(p, iid)


@router.post("/initiatives/{iid}/restore", tags=["initiatives"],
             summary="Restore an archived initiative to the board")
def restore_initiative(iid: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.initiatives.restore(p, iid)


@router.delete("/initiatives/{iid}/purge", tags=["initiatives"], status_code=204,
               summary="Permanently delete an archived initiative")
def purge_initiative(iid: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    svc.initiatives.purge(p, iid)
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
def preview_report(template_id: int, limit: int = Query(100, le=100), crews: str = Query("", description="Only these crews' rows, comma separated; - = no crew"),
                   streams: str = Query("", description="Only these streams' rows: ids, comma separated"),
                   svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.reports.preview(p, template_id, limit=limit, crews=crews.split(","), streams=streams.split(","))


@router.post("/reports/templates/{template_id}/email-preview", tags=["reports"])
def email_preview_report(template_id: int, body: s.ReportSendIn,
                         svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.reports.email_preview(p, template_id, body.email_groups, audiences=body.audiences, crews=body.crews, streams=body.streams, person=body.person)


@router.post("/reports/templates/{template_id}/send", tags=["reports"])
def send_report(template_id: int, body: s.ReportSendIn,
                svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.reports.send(p, template_id, email_groups=body.email_groups, dry_run=body.dry_run, audiences=body.audiences, crews=body.crews, streams=body.streams,
                            skip_empty=body.skip_empty)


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
    if not p.can("admin.meta"):
        svc.reports.may_send(p)
    return {"items": svc.email_groups.list(p, readers=not p.can("admin.meta"))}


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


# ── settings ──────────────────────────────────────────────────────────────

@router.get("/admin/settings", tags=["settings"], summary="Everything an admin can set, and what the server has fixed")
def get_app_settings(svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.config.get(p)


@router.patch("/admin/settings", tags=["settings"], summary="Change settings; only the ones given")
def patch_app_settings(body: s.SettingsIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.config.update(p, body.values, body.version)


# ── notifications (reminders / escalations) ───────────────────────────────

@router.get("/admin/notifications/settings", tags=["notifications"])
def get_notify_settings(svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.notify.get_settings(p)


@router.patch("/admin/notifications/settings", tags=["notifications"])
def patch_notify_settings(body: s.NotifySettingsIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.notify.update_settings(p, body.data())


@router.get("/admin/mail/sample/{kind}", tags=["notifications"], summary="How an automatic email looks")
def mail_sample(kind: str, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.mailer.sample(p, kind)


@router.post("/admin/mail/test", tags=["notifications"], summary="Send a test email to one address")
def mail_test(body: s.MailTest, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.mailer.test(p, body.to)


@router.get("/admin/mail/log", tags=["notifications"], summary="The latest emails: waiting, sent or failed")
def mail_log(days: int | None = Query(None, ge=1, le=3660), kind: str | None = None, status: str | None = None, q: str | None = Query(None, max_length=200),
             since: date | None = None, until: date | None = None, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.mailer.log(p, days, kind, status, q, since, until)


@router.get("/admin/mail/log/{mid}", tags=["notifications"], summary="One email as it was sent, and its audit history")
def mail_one(mid: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.mailer.sent_mail(p, mid)


@router.post("/admin/mail/log/{mid}/retry", tags=["notifications"])
def mail_retry(mid: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.mailer.retry(p, mid)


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


@router.post("/access", tags=["teams"], summary="Give several people access to several streams or SWCIs")
def give_access(body: s.AccessBulkIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.access.bulk(p, body.data())


@router.post("/streams/{tid}/access", tags=["teams"], summary="Give somebody access to a stream, adding them to Lego if they are new")
def give_stream_access(tid: int, body: s.AccessIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.access.stream(p, tid, body.data())


@router.post("/work/swcis/{app_id}/access", tags=["work"], summary="Give somebody access to a SWCI, adding them to Lego if they are new")
def give_swci_access(app_id: int, body: s.AccessIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.access.swci(p, app_id, body.data())


@router.delete("/admin/teams/{tid}/members/{user_id}", tags=["teams"])
@router.delete("/streams/{tid}/members/{user_id}", tags=["teams"], summary="Remove a stream member (same rules as adding)")
def remove_team_member(tid: int, user_id: str, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.teams.remove_member(p, tid, user_id)


# ── crews ─────────────────────────────────────────────────────────────────

@router.get("/crews", tags=["crews"], summary="Crews the caller can see: their streams' and their own")
def list_crews(svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.crews.list(p)


@router.get("/crews/progress", tags=["crews"], summary="How the crews' SWCIs are doing (read-only); ?crew= for one crew")
def crew_progress(request: Request, crew: int | None = None, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.fast.send(request, p, lambda: svc.crews.progress(p, crew))


@router.get("/crews/tower", tags=["crews"], summary="Control Tower of the crews' SWCIs (read-only); ?crew= for one crew")
def crew_tower(request: Request, crew: int | None = None, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.fast.send(request, p, lambda: svc.crews.tower(p, crew))


@router.get("/crews/scores", tags=["crews"], summary="This quarter's scores of the crews' SWCIs, with the last one; ?crew= for one crew")
def crew_scores(crew: int | None = None, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.crews.scores_of(p, crew)


@router.post("/crews", tags=["crews"], status_code=201, summary="Add a crew to a stream (admins and the stream's leads)")
def create_crew(body: s.CrewIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.crews.create(p, body.data())


@router.patch("/crews/{cid}", tags=["crews"])
def update_crew(cid: int, body: s.CrewIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.crews.update(p, cid, body.data())


@router.delete("/crews/{cid}", tags=["crews"], status_code=204, summary="Delete a crew; its SWCIs stay in the stream")
def delete_crew(cid: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    svc.crews.delete(p, cid)
    return Response(status_code=204)


@router.post("/crews/{cid}/members", tags=["crews"], summary="Add or re-role a crew lead or member")
def add_crew_member(cid: int, body: s.CrewMemberIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.crews.add_member(p, cid, body.user_id, body.role, body.display_name, body.email)


@router.delete("/crews/{cid}/members/{user_id}", tags=["crews"])
def remove_crew_member(cid: int, user_id: str, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.crews.remove_member(p, cid, user_id)


@router.put("/crews/{cid}/swcis", tags=["crews"], summary="Put SWCIs of the stream in the crew, or take them out")
def set_crew_swcis(cid: int, body: s.CrewSwcisIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.crews.set_swcis(p, cid, body.application_ids, body.mode)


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


@router.get("/events", tags=["inbox"], summary="Live updates (Server-Sent Events): the caller's inbox, as it changes",
            response_class=StreamingResponse)
def live_events(request: Request, p: Principal = Depends(principal)):
    """One long-lived stream per open tab. Events: ``hello`` once, then ``inbox`` whenever a notice lands for the caller;
    a comment line every 25 s keeps proxies from closing it. The browser reconnects by itself if it drops."""
    return StreamingResponse(live.stream(request, p.user_id), media_type="text/event-stream; charset=utf-8",
                             headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no", "Connection": "keep-alive"})


@router.post("/usage", tags=["usage"], summary="The browser's record of where its user went (screens, active minutes, features)")
def usage_record(body: dict, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.usage.record(p, body)


@router.get("/admin/usage", tags=["admin"], summary="Usage: who is online, hours, screens and features over a period (admins)")
def usage_report(days: int = 30, tz: int = Query(0, ge=-900, le=900, description="The browser's getTimezoneOffset()"),
                 svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.usage.report(p, days, tz)


@router.get("/admin/usage/people/{user_id}", tags=["admin"], summary="One person's use: visits, screens, features, changes (admins)")
def usage_person(user_id: str, days: int = 30, tz: int = Query(0, ge=-900, le=900),
                 svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.usage.person(p, user_id, days, tz)


@router.get("/admin/live", tags=["admin"], summary="Live updates: how many people and streams are connected")
def live_stats(p: Principal = Depends(principal)):
    p.require("admin.meta")
    return live.hub.stats()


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


# ── initiative data: schemas, templates, rows ─────────────────────────────

@router.get("/schema-templates", tags=["initiative data"])
def list_templates(svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.idata.templates(p)


@router.post("/schema-templates", tags=["initiative data"], status_code=201,
             summary="Create a template: from columns, a clone of another template, or an initiative's schema")
def create_template(body: s.TemplateIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.idata.create_template(p, body.data())


@router.patch("/schema-templates/{tid}", tags=["initiative data"])
def update_template(tid: int, body: s.TemplateIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.idata.update_template(p, tid, body.data())


@router.delete("/schema-templates/{tid}", tags=["initiative data"], status_code=204)
def delete_template(tid: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    svc.idata.delete_template(p, tid)
    return Response(status_code=204)


@router.get("/initiatives/{iid}/schema", tags=["initiative data"])
def get_schema(iid: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.idata.schema(p, iid)


@router.put("/initiatives/{iid}/schema", tags=["initiative data"],
            summary="Set the columns. Dropped columns are hidden (data kept); unsafe type changes are refused")
def put_schema(iid: int, body: s.SchemaIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.idata.save_schema(p, iid, body.data())


@router.get("/initiatives/{iid}/items", tags=["initiative data"])
def list_items(request: Request, iid: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.fast.send(request, p, lambda: svc.idata.items(p, iid))


@router.post("/initiatives/{iid}/items", tags=["initiative data"], status_code=201)
def create_item(iid: int, body: s.ItemIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.idata.create_item(p, iid, body.data())


@router.patch("/initiatives/{iid}/items/{item_id}", tags=["initiative data"])
def update_item(iid: int, item_id: int, body: s.ItemIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.idata.update_item(p, iid, item_id, body.data())


@router.get("/initiatives/{iid}/items/{item_id}/history", tags=["initiative data"],
            summary="Audit history for one initiative row")
def item_history(iid: int, item_id: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return {"items": svc.idata.history(p, iid, item_id)}


@router.post("/initiatives/{iid}/items/bulk", tags=["initiative data"], summary="Set status/owner/due date on, or delete, many rows")
def bulk_items(iid: int, body: s.ItemsBulk, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.idata.bulk(p, iid, body.data())


@router.get("/initiatives/{iid}/clear", tags=["initiative data"], summary="What clearing the data would delete")
def clear_info(iid: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.idata.clear_info(p, iid)


@router.post("/initiatives/{iid}/clear", tags=["initiative data"], summary="Delete all (or all finished) rows; columns and settings stay")
def clear_data(iid: int, body: s.ClearData, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.idata.clear(p, iid, body.model_dump())


@router.post("/initiatives/{iid}/items/paste", tags=["initiative data"], summary="Read pasted cells; suggests mapping and columns")
def paste_items(iid: int, body: s.PasteIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.idata.read_paste(p, iid, body.text, body.has_header)


@router.post("/initiatives/{iid}/items/upload", tags=["initiative data"], summary="Read an Excel/CSV file; same result as paste")
async def upload_items(iid: int, file: UploadFile = File(...), has_header: bool = Form(True), sheet: Optional[str] = Form(None),
                       svc: Services = Depends(services), p: Principal = Depends(principal)):
    """Excel: every tab is scored against the initiative's columns and the best one read (or ``sheet``); ``sheets`` lists them all."""
    from starlette.concurrency import run_in_threadpool
    data = await file.read()
    return await run_in_threadpool(svc.idata.read_file, p, iid, file.filename or "", data, has_header, sheet or None)


@router.post("/initiatives/{iid}/items/preview", tags=["initiative data"], summary="Dry run: what each row would do")
def preview_items(iid: int, body: s.ItemsImport, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.idata.import_rows(p, iid, body.model_dump(), commit=False)


@router.post("/initiatives/{iid}/items/import", tags=["initiative data"], summary="Import the valid rows in one transaction")
def import_items(iid: int, body: s.ItemsImport, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.idata.import_rows(p, iid, body.model_dump(), commit=True)


@router.post("/initiatives/{iid}/resync/preview", tags=["initiative data"],
             summary="Compare a fresh source extract with the rows: new, closed, reopened, changed, missing (no writes)")
def resync_preview(iid: int, body: s.ResyncIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.resync.run(p, iid, body.model_dump(), commit=False)


@router.get("/initiatives/{iid}/resync/settings", tags=["initiative data"], summary="What Lego remembers about this initiative's source extract")
def resync_settings(iid: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.resync.settings(p, iid)


@router.put("/initiatives/{iid}/resync/settings", tags=["initiative data"], summary="Edit the remembered status column, status words, header names and column owners")
def save_resync_settings(iid: int, body: s.ResyncSettingsIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.resync.save_settings(p, iid, body.model_dump())


@router.post("/initiatives/{iid}/resync/apply", tags=["initiative data"],
             summary="Apply a resync in one transaction: add, update, close or reopen rows and take back or send back SWCI work")
def resync_apply(iid: int, body: s.ResyncIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.resync.run(p, iid, body.model_dump(), commit=True)


# ── prioritised work per application (SWCI) ───────────────────────────────

@router.get("/work/contacts", tags=["work"], summary="SWCI leads, crew and email group of every application")
def work_contacts(request: Request, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.fast.send(request, p, lambda: svc.prio.contacts(p))


@router.put("/work/contacts", tags=["work"], summary="Set leads / crew / email group on one or many applications")
def set_work_contacts(body: s.ContactsIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.prio.set_contacts(p, body.data())


@router.get("/work/mine", tags=["work"], summary="My work: what the risk team prioritised for the SWCIs I lead or cover")
def my_swci_work(request: Request, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.fast.send(request, p, lambda: svc.prio.mine(p))


@router.post("/work/alert", tags=["work"], summary="Tell SWCI leads in Lego about their open items and dates")
def alert_work(body: s.WorkAlert, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.prio.alert(p, body.data())


@router.post("/work/alert/preview", tags=["work"], summary="The email an alert would send, and to whom")
def alert_work_preview(body: s.WorkAlert, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.prio.alert_preview(p, body.data())


@router.post("/work/swcis", tags=["work"], status_code=201, summary="Register a SWCI with its lead and delegates")
def create_swci(body: s.SwciIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.prio.save_swci(p, None, body.data())


@router.patch("/work/swcis/{app_id}", tags=["work"])
def update_swci(app_id: int, body: s.SwciIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.prio.save_swci(p, app_id, body.data())


@router.delete("/work/swcis/{app_id}", tags=["work"], status_code=204, summary="Delete a SWCI nothing refers to")
def delete_swci(app_id: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    svc.prio.delete_swci(p, app_id)
    return Response(status_code=204)


@router.post("/work/swcis/paste", tags=["work"], summary="Add or update many SWCIs from pasted cells (preview unless commit)")
def paste_swcis(body: s.SwciPaste, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.prio.paste_swcis(p, body.data())


@router.get("/scores", tags=["scores"], summary="Scorecard of a period: every SWCI the caller may compare")
def scores_ranking(request: Request, period: str | None = None, initiative: int | None = None,
                   svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.fast.send(request, p, lambda: svc.scores.ranking(p, period, initiative))


@router.get("/scores/mine", tags=["scores"], summary="Scores of the SWCIs I lead or cover")
def scores_mine(svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.scores.mine(p)


@router.get("/scores/{app_id}", tags=["scores"], summary="One SWCI: score, parts, trend, and what cost points")
def scores_detail(app_id: int, period: str | None = None, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.scores.detail(p, app_id, period)


@router.post("/scores/{app_id}/notes", tags=["scores"], status_code=201, summary="Comment on, or dispute, a period's score")
def scores_note(app_id: int, body: s.ScoreNote, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.scores.note(p, app_id, body.data())


@router.get("/explorer", tags=["work"], summary="Every initiative row the caller may see, with its one status")
def explorer_rows(request: Request, packed: bool = False, part: str = Query("", pattern="^(todo|open|done)?$"),
                   svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.fast.send(request, p, lambda: svc.explorer.packed(p, part) if packed else svc.explorer.rows(p, part=part))


@router.get("/tower", tags=["work"], summary="Control Tower: rows per status, by SWCI and initiative")
def tower(request: Request, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.fast.send(request, p, lambda: svc.explorer.tower(p))


@router.get("/work/overview", tags=["work"], summary="Applications with how much is open, blocked, overdue, awaiting sign-off")
def work_overview(request: Request, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.fast.send(request, p, lambda: svc.prio.overview(p))


@router.get("/work/items", tags=["work"], summary="Prioritised work the caller may see")
def work_items(request: Request, only: str = Query("", pattern="^(attention)?$"), person: str = Query("", max_length=128), done: bool = True,
               svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.fast.send(request, p, lambda: svc.prio.items(p, only=only, person=person, done=done))


@router.get("/team", tags=["work"], summary="What the people of the streams I run are working on (leads, admins)")
def team_view(request: Request, days: int = Query(7, ge=1, le=90), svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.fast.send(request, p, lambda: svc.team_view.overview(p, days))


@router.get("/team/people/{user_id}", tags=["work"], summary="What one of them did lately")
def team_person(user_id: str, days: int = Query(7, ge=1, le=90), svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.team_view.person(p, user_id, days)


@router.get("/work/items/{pid}", tags=["work"])
def work_item(pid: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.prio.detail(p, pid)


@router.patch("/work/items/{pid}", tags=["work"], summary="Change the date or note (leads)")
def change_work(pid: int, body: s.WorkChange, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.prio.change(p, pid, body.data())


@router.post("/work/items/{pid}/report", tags=["work"], summary="Report progress (SWCI leads)")
def report_work(pid: int, body: s.WorkReport, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.prio.report(p, pid, body.data())


@router.post("/work/items/{pid}/comments", tags=["work"], summary="Discuss an item; @login tells that person (anyone who can see it)")
def discuss_work(pid: int, body: s.Comment, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.prio.discuss(p, pid, body.body)


@router.post("/work/items/{pid}/ack", tags=["work"], summary="Accept a new priority, or send it back (SWCI leads)")
def ack_work(pid: int, body: s.WorkAck, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.prio.acknowledge(p, pid, body.data())


@router.post("/work/items/{pid}/sign-off", tags=["work"], summary="Accept, or send back (risk leads)")
def sign_off_work(pid: int, body: s.WorkSignOff, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.prio.sign_off(p, pid, body.data())


@router.get("/work/notices", tags=["work"], summary="What the SWCI leads haven't been emailed yet: new, changed and removed work, per SWCI and person")
def work_notices(app_id: int | None = None, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.prio.notices(p, app_id)


@router.post("/work/notices/preview", tags=["work"], summary="The email each person would get (only their changes)")
def work_notices_preview(body: s.WorkNotify, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.prio.notice_preview(p, body.data())


@router.post("/work/notices/send", tags=["work"], summary="Email the SWCI leads what changed since their last email (Notify SWCI leads)")
def work_notices_send(body: s.WorkNotify, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.prio.notice_send(p, body.data())


@router.post("/work/report", tags=["work"], summary="SWCI leads: the same status on many items at once (one comment for all)")
def report_work_many(body: s.WorkReportMany, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.prio.report_many(p, body.data())


@router.post("/work/chase", tags=["work"], summary="Risk team: chase the SWCI leads of work not reported yet (in-app notice and email; kept in history)")
def chase_work(body: s.WorkChase, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.prio.chase(p, body.data())


@router.post("/work/items/{pid}/undo-verify", tags=["work"], summary="Put an item closed externally by mistake back to Verify (reason required)")
def undo_verify_work(pid: int, body: s.WorkUndoVerify, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.prio.undo_verify(p, pid, body.data())


@router.post("/work/undo-verify", tags=["work"], summary="Put many items closed externally by mistake back to Verify (one reason)")
def undo_verify_many(body: s.WorkUndoVerifyMany, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.prio.undo_verify_many(p, body.data())


@router.post("/work/sign-off", tags=["work"], summary="Sign off many reported items at once, or send them back with one reason (stream risk leads)")
def sign_off_work(body: s.WorkSignOffMany, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.prio.sign_off_many(p, body.data())


@router.post("/work/verify", tags=["work"], summary="Verify queue: close many items externally (done), or send them back as still open (Risk team)")
def verify_work(body: s.WorkVerifyMany, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.prio.verify_many(p, body.data())


@router.post("/work/items/{pid}/external", tags=["work"], summary="External check (Risk team): closed = done in one step; open = back to the SWCI lead")
def external_work(pid: int, body: s.WorkExternal, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.prio.external_check(p, pid, body.data())


@router.post("/work/items/{pid}/complete", tags=["work"], summary="Mark complete after external closed (Risk team)")
def complete_work(pid: int, body: s.WorkComplete, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.prio.complete_item(p, pid, body.data())


@router.post("/work/withdraw", tags=["work"], summary="Pull back many prioritised items at once: back to To prioritise (one reason for all)")
def withdraw_work_many(body: s.WorkWithdrawMany, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.prio.withdraw_many(p, body.data())


@router.post("/work/items/{pid}/withdraw", tags=["work"], status_code=204)
def withdraw_work(pid: int, body: s.WorkWithdraw, svc: Services = Depends(services), p: Principal = Depends(principal)):
    svc.prio.withdraw(p, pid, body.data())
    return Response(status_code=204)


@router.get("/work/applications/{app_id}", tags=["work"], summary="One application: its priorities and what could be prioritised")
def work_app(app_id: int, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.prio.app_view(p, app_id)


@router.post("/work/applications/{app_id}/prioritise", tags=["work"], status_code=201)
def prioritise(app_id: int, body: s.PrioritiseIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.prio.prioritise(p, app_id, body.model_dump(mode="json"))


@router.put("/work/applications/{app_id}/order", tags=["work"])
def order_work(app_id: int, body: s.WorkOrder, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.prio.reorder(p, app_id, body.ids)


@router.post("/work/applications/{app_id}/email/draft", tags=["work"], summary="The email that prioritising these would send")
def draft_work_email(app_id: int, body: s.PrioritiseIn, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.prio.draft_mail(p, app_id, body.model_dump(mode="json"))


@router.post("/work/applications/{app_id}/email/preview", tags=["work"])
def preview_work_email(app_id: int, body: s.WorkEmail, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.prio.email(p, app_id, body.data(), send=False)


@router.post("/work/applications/{app_id}/email/send", tags=["work"])
def send_work_email(app_id: int, body: s.WorkEmail, svc: Services = Depends(services), p: Principal = Depends(principal)):
    return svc.prio.email(p, app_id, body.data(), send=True)
