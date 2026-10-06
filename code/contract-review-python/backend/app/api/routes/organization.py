"""组织与权限相关路由。"""

from __future__ import annotations

import uuid as uuidlib

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import Principal, parse_json, require_permission, require_principal
from app.db.models import Department, Tenant, User
from app.db.session import get_db
from app.services.rbac import list_role_permissions, set_role_permissions

router = APIRouter(tags=["organization"])


@router.get("/organization/users")
def org_users(
    principal: Principal = Depends(require_permission("organization:read")),
    db: Session = Depends(get_db),
):
    rows = db.execute(select(User).where(User.tenant_id == principal.tenant_id)).scalars().all()
    return {"items": [{"id": r.id, "username": r.username, "display_name": r.display_name, "role": r.role, "status": r.status} for r in rows]}


@router.get("/organization/tenant")
def tenant_info(principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    tenant = db.get(Tenant, principal.tenant_id)
    return {
        "id": principal.tenant_id,
        "name": tenant.name if tenant else "默认租户",
        "status": tenant.status if tenant else "active",
        "settings": parse_json(tenant.settings, {}) if tenant else {},
    }


@router.get("/organization/departments")
def departments(
    principal: Principal = Depends(require_permission("organization:read")),
    db: Session = Depends(get_db),
):
    rows = db.execute(select(Department).where(Department.tenant_id == principal.tenant_id)).scalars().all()
    return {"items": [{"id": r.id, "name": r.name, "parent_id": r.parent_id, "status": r.status} for r in rows]}


@router.post("/organization/departments")
def create_department(
    payload: dict,
    principal: Principal = Depends(require_permission("organization:write")),
    db: Session = Depends(get_db),
):
    row = Department(
        tenant_id=principal.tenant_id,
        name=payload.get("name") or "未命名部门",
        parent_id=payload.get("parent_id") or payload.get("parentId"),
        status=payload.get("status") or "active",
    )
    db.add(row)
    db.commit()
    return {"id": row.id, "item": {"id": row.id, "name": row.name, "parent_id": row.parent_id, "status": row.status}}


@router.get("/organization/roles")
def roles(
    principal: Principal = Depends(require_permission("organization:read")),
    db: Session = Depends(get_db),
):
    return {"items": list_role_permissions(db, tenant_id=principal.tenant_id)}


@router.put("/organization/roles/{role}/permissions")
def update_role_permissions(
    role: str,
    payload: dict,
    principal: Principal = Depends(require_permission("organization:write")),
    db: Session = Depends(get_db),
):
    perms = set_role_permissions(
        db,
        tenant_id=principal.tenant_id,
        role=role,
        permissions=payload.get("permissions") or [],
        updated_by=principal.user_id,
    )
    return {"updated": True, "role": role, "permissions": perms}


@router.post("/organization/users")
def create_user(
    payload: dict,
    principal: Principal = Depends(require_permission("organization:write")),
    db: Session = Depends(get_db),
):
    from passlib.hash import bcrypt

    row = User(
        fingerprint_id=str(uuidlib.uuid4()),
        tenant_id=principal.tenant_id,
        username=payload.get("username"),
        display_name=payload.get("display_name"),
        password_hash=bcrypt.hash(payload.get("password") or "ChangeMe123"),
        role=payload.get("role") or "reviewer",
    )
    db.add(row)
    db.commit()
    return {"id": row.id}


@router.patch("/organization/users/{uid}")
def patch_user(
    uid: int,
    payload: dict,
    principal: Principal = Depends(require_permission("organization:write")),
    db: Session = Depends(get_db),
):
    row = db.get(User, uid)
    if row:
        for k in ("display_name", "role", "status"):
            if k in payload:
                setattr(row, k, payload[k])
        if payload.get("password"):
            from app.api.routes.auth import hash_password
            from app.services.login_guard import DEFAULT_WEAK_PASSWORDS
            from app.utils.dt import utc_now

            pwd = str(payload.get("password"))
            if pwd in DEFAULT_WEAK_PASSWORDS:
                raise HTTPException(status_code=400, detail="不能设置为系统默认弱口令")
            if len(pwd) < 8:
                raise HTTPException(status_code=400, detail="密码至少 8 位")
            row.password_hash = hash_password(pwd)
            row.password_changed_at = utc_now()
        db.commit()
    return {"updated": True}
