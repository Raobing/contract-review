"""RBAC：角色权限加载、校验与持久化。"""

from __future__ import annotations

from typing import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import RolePermission

DEFAULT_ROLE_PERMISSIONS: dict[str, list[str]] = {
    "admin": ["*"],
    "legal_manager": [
        "contract:read",
        "contract:write",
        "approval:write",
        "risk:write",
        "knowledge:write",
        "organization:read",
        "organization:write",
        "system:read",
    ],
    "reviewer": [
        "contract:read",
        "contract:write",
        "approval:read",
        "risk:read",
        "knowledge:read",
        "organization:read",
        "system:read",
    ],
}

def ensure_default_role_permissions(db: Session, tenant_id: str = "default") -> None:
    existing = {
        r.role
        for r in db.execute(select(RolePermission).where(RolePermission.tenant_id == tenant_id)).scalars().all()
    }
    changed = False
    for role, perms in DEFAULT_ROLE_PERMISSIONS.items():
        if role in existing:
            continue
        db.add(RolePermission(tenant_id=tenant_id, role=role, permissions=list(perms)))
        changed = True
    if changed:
        db.commit()


def get_role_permissions(db: Session, *, tenant_id: str, role: str) -> list[str]:
    ensure_default_role_permissions(db, tenant_id)
    row = db.execute(
        select(RolePermission).where(RolePermission.tenant_id == tenant_id, RolePermission.role == role)
    ).scalar_one_or_none()
    if row and isinstance(row.permissions, list):
        return list(row.permissions)
    return list(DEFAULT_ROLE_PERMISSIONS.get(role) or [])


def list_role_permissions(db: Session, *, tenant_id: str) -> list[dict]:
    ensure_default_role_permissions(db, tenant_id)
    rows = db.execute(select(RolePermission).where(RolePermission.tenant_id == tenant_id).order_by(RolePermission.role)).scalars().all()
    items = [{"role": r.role, "name": r.role, "permissions": list(r.permissions or [])} for r in rows]
    # 补齐默认角色（若库空）
    seen = {i["role"] for i in items}
    for role, perms in DEFAULT_ROLE_PERMISSIONS.items():
        if role not in seen:
            items.append({"role": role, "name": role, "permissions": list(perms)})
    return items


def set_role_permissions(db: Session, *, tenant_id: str, role: str, permissions: Iterable[str], updated_by: int | None = None) -> list[str]:
    ensure_default_role_permissions(db, tenant_id)
    perms = [str(p) for p in permissions]
    row = db.execute(
        select(RolePermission).where(RolePermission.tenant_id == tenant_id, RolePermission.role == role)
    ).scalar_one_or_none()
    if row:
        row.permissions = perms
        row.updated_by = updated_by
    else:
        db.add(RolePermission(tenant_id=tenant_id, role=role, permissions=perms, updated_by=updated_by))
    db.commit()
    return perms


def has_permission(db: Session, *, tenant_id: str, role: str, permission: str) -> bool:
    if role == "admin":
        return True
    perms = get_role_permissions(db, tenant_id=tenant_id, role=role)
    if "*" in perms:
        return True
    if permission in perms:
        return True
    # 写权限隐含读
    if permission.endswith(":read"):
        write = permission.replace(":read", ":write")
        if write in perms:
            return True
    return False
