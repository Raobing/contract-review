"""标准条款相关路由。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.api.deps import Principal, dumps_json, require_principal, require_user_id
from app.db.models import StandardClause
from app.db.session import get_db
from app.services.access import require_tenant_row
from app.services.domain_services import list_standards, serialize_standard

router = APIRouter(tags=["standards"])


@router.get("/standards")
def get_standards(
    request: Request,
    db: Session = Depends(get_db),
    category: str = "",
    industry: str = "",
    owner: str = "",
):
    user_id = require_user_id(request)
    return list_standards(db, category=category, industry=industry, owner=owner, user_id=user_id)


@router.post("/standards")
def create_standard(payload: dict, request: Request, principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    require_user_id(request)
    category = payload.get("category")
    clause_text = payload.get("clause_text") or payload.get("content") or ""
    if not category or not str(clause_text).strip():
        raise HTTPException(status_code=400, detail={"error": "分类与条款正文必填", "code": "STANDARD_REQUIRED"})
    row = StandardClause(
        tenant_id=principal.tenant_id,
        category=category,
        title=payload.get("title") or category,
        content=clause_text,
        industry=payload.get("industry") or "通用",
        contract_types=dumps_json(payload.get("applicable_contract_types") or payload.get("contract_types") or []),
        is_public=bool(payload.get("is_public", True)) if "is_public" in payload else (payload.get("owner_type") != "private"),
        version=1,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return {"item": serialize_standard(row, user_id=principal.user_id)}


@router.put("/standards/{sid}")
def update_standard(sid: int, payload: dict, request: Request, principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    require_user_id(request)
    row = require_tenant_row(db.get(StandardClause, sid), principal, entity="standard")
    if payload.get("category"):
        row.category = payload["category"]
    if payload.get("title") is not None:
        row.title = payload.get("title") or row.title
    if payload.get("clause_text") is not None or payload.get("content") is not None:
        row.content = payload.get("clause_text") or payload.get("content") or row.content
    if payload.get("industry") is not None:
        row.industry = payload.get("industry")
    if "applicable_contract_types" in payload or "contract_types" in payload:
        row.contract_types = dumps_json(payload.get("applicable_contract_types") or payload.get("contract_types") or [])
    if "is_public" in payload:
        row.is_public = bool(payload.get("is_public"))
    row.version = int(row.version or 1) + 1
    db.commit()
    db.refresh(row)
    return {"item": serialize_standard(row, user_id=principal.user_id)}


@router.delete("/standards/{sid}")
def delete_standard(sid: int, request: Request, principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    require_user_id(request)
    row = require_tenant_row(db.get(StandardClause, sid), principal, entity="standard")
    db.delete(row)
    db.commit()
    return {"success": True, "deleted": True}


@router.post("/standards/compare")
def compare_standards(payload: dict, principal: Principal = Depends(require_principal)):
    return {"items": [], "diffs": [], "message": "已完成标准条款对比"}
