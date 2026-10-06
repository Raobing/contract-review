"""审查模板相关路由。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import Principal, parse_json, require_principal
from app.db.models import ReviewTemplate, TemplateVersion
from app.db.session import get_db
from app.services.access import require_tenant_row
from app.services.domain_services import (
    apply_template_payload,
    list_templates,
    serialize_template,
    snapshot_template,
)

router = APIRouter(tags=["templates"])


@router.get("/templates")
def templates(
    db: Session = Depends(get_db),
    page: int = 1,
    page_size: int = 20,
    q: str = "",
    is_active: str | None = None,
):
    return list_templates(db, page=page, page_size=page_size, q=q, is_active=is_active)


@router.post("/templates", status_code=201)
def create_template(payload: dict, principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    tid = payload.get("id")
    if not tid or not payload.get("name"):
        raise HTTPException(status_code=400, detail={"error": "id 与 name 必填", "code": "TEMPLATE_REQUIRED"})
    if db.get(ReviewTemplate, tid):
        raise HTTPException(status_code=409, detail={"error": "模板 ID 已存在", "code": "TEMPLATE_EXISTS"})
    row = ReviewTemplate(
        id=tid,
        tenant_id=principal.tenant_id,
        name=payload.get("name"),
        is_system=False,
        is_active=True if payload.get("is_active", True) else False,
    )
    apply_template_payload(row, payload)
    db.add(row)
    db.commit()
    db.refresh(row)
    return serialize_template(row)


@router.put("/templates/{template_id}")
def update_template(template_id: str, payload: dict, principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    row = require_tenant_row(db.get(ReviewTemplate, template_id), principal, entity="template")
    if row.is_system and payload.get("is_system") is False:
        raise HTTPException(status_code=400, detail={"error": "系统模板不可修改系统标记", "code": "SYSTEM_TEMPLATE"})
    snapshot_template(db, row, changed_by=str(principal.user_id or "system"))
    apply_template_payload(row, payload)
    db.commit()
    db.refresh(row)
    return serialize_template(row)


@router.delete("/templates/{template_id}")
def delete_template(template_id: str, principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    row = require_tenant_row(db.get(ReviewTemplate, template_id), principal, entity="template")
    if row.is_system:
        raise HTTPException(status_code=400, detail={"error": "系统模板不可删除", "code": "SYSTEM_TEMPLATE"})
    db.delete(row)
    db.commit()
    return {"deleted": True, "id": template_id}


@router.get("/templates/{template_id}/versions")
def template_versions(template_id: str, principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    row = require_tenant_row(db.get(ReviewTemplate, template_id), principal, entity="template")
    rows = (
        db.execute(select(TemplateVersion).where(TemplateVersion.template_id == template_id).order_by(TemplateVersion.version.desc()))
        .scalars()
        .all()
    )
    items = [
        {
            "id": r.id,
            "template_id": r.template_id,
            "version": r.version,
            "snapshot": parse_json(r.snapshot, {}),
            "changed_by": r.changed_by,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]
    if not items:
        items = [
            {
                "id": f"{template_id}-current",
                "template_id": template_id,
                "version": 1,
                "snapshot": serialize_template(row),
                "changed_by": "system",
                "created_at": row.updated_at.isoformat() if row.updated_at else None,
            }
        ]
    return {"items": items, "total": len(items)}


@router.post("/templates/{template_id}/revert/{version}")
def revert_template(template_id: str, version: int, principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    row = require_tenant_row(db.get(ReviewTemplate, template_id), principal, entity="template")
    snap = db.execute(
        select(TemplateVersion).where(TemplateVersion.template_id == template_id, TemplateVersion.version == version)
    ).scalar_one_or_none()
    if not snap:
        raise HTTPException(status_code=404, detail={"error": "版本不存在", "code": "VERSION_NOT_FOUND"})
    snapshot_template(db, row, changed_by=str(principal.user_id or "system"))
    data = parse_json(snap.snapshot, {})
    apply_template_payload(row, data)
    db.commit()
    db.refresh(row)
    return serialize_template(row)
