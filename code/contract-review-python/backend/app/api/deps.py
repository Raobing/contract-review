from __future__ import annotations

import json
from typing import Any, Optional

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import User
from app.db.session import get_db


class Principal:
    def __init__(
        self,
        user_id: Optional[int],
        tenant_id: str = "default",
        role: str = "reviewer",
        department_id: Optional[int] = None,
    ):
        self.user_id = user_id
        self.tenant_id = tenant_id
        self.role = role
        self.department_id = department_id


def get_request_user_id(request: Request, x_user_id: Optional[str] = None) -> Optional[int]:
    # 兼容 Depends 注入与路由内直接调用 require_user_id(request)
    # 注意：不能把 Header() 当作默认参数，否则手动调用时会挡住 request.headers
    settings = get_settings()
    principal = getattr(request.state, "principal", None)
    if principal and principal.user_id:
        return int(principal.user_id)
    auth = request.headers.get("Authorization") or request.headers.get("authorization") or ""
    if auth.lower().startswith("bearer "):
        try:
            import jwt

            payload = jwt.decode(auth.split(" ", 1)[1], settings.jwt_secret, algorithms=["HS256"])
            uid = payload.get("userId") or payload.get("sub")
            if uid is not None and str(uid).isdigit():
                return int(uid)
        except Exception:
            if settings.effective_jwt_auth_enabled:
                return None
    header_uid = x_user_id if isinstance(x_user_id, (str, int)) else None
    if header_uid is None:
        header_uid = request.headers.get("X-User-ID") or request.headers.get("x-user-id")
    if header_uid is not None and str(header_uid).isdigit() and settings.allow_x_user_id_auth:
        return int(header_uid)
    return None


def require_user_id(request: Request, x_user_id: Optional[str] = None) -> int:
    user_id = get_request_user_id(request, x_user_id)
    if not user_id:
        raise HTTPException(status_code=401, detail="User ID is required.")
    return user_id


def get_tenant_id(
    request: Request,
    x_tenant_id: Optional[str] = Header(default=None, alias="X-Tenant-ID"),
) -> str:
    if x_tenant_id:
        return x_tenant_id
    principal = getattr(request.state, "principal", None)
    if principal and principal.tenant_id:
        return principal.tenant_id
    return "default"


def get_principal(
    request: Request,
    db: Session = Depends(get_db),
    x_user_id: Optional[str] = Header(default=None, alias="X-User-ID"),
    x_tenant_id: Optional[str] = Header(default=None, alias="X-Tenant-ID"),
    authorization: Optional[str] = Header(default=None),
) -> Principal:
    settings = get_settings()
    tenant_id = x_tenant_id or "default"
    role = "reviewer"
    department_id = None
    user_id = None
    jwt_ok = False

    if authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1]
        try:
            import jwt

            payload = jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])
            user_id = int(payload.get("sub") or payload.get("userId") or 0) or None
            tenant_id = payload.get("tenantId") or tenant_id
            role = payload.get("role") or role
            jwt_ok = True
        except Exception:
            if settings.effective_jwt_auth_enabled:
                raise HTTPException(status_code=401, detail="无效的访问令牌。")

    # 生产 / JWT 开启时禁止仅凭 X-User-ID 绕过鉴权
    if not user_id and x_user_id and str(x_user_id).isdigit():
        if settings.allow_x_user_id_auth:
            user_id = int(x_user_id)
        elif not jwt_ok and settings.effective_jwt_auth_enabled:
            raise HTTPException(status_code=401, detail="生产环境必须使用 JWT，禁止仅凭 X-User-ID 鉴权。")

    if settings.effective_jwt_auth_enabled and not jwt_ok and not user_id:
        # 留给 require_principal 抛 401；此处不强制，以便公开接口仍可依赖 get_principal
        pass

    if user_id:
        user = db.get(User, user_id)
        if user:
            tenant_id = user.tenant_id or tenant_id
            role = user.role or role
            department_id = user.department_id

    principal = Principal(user_id=user_id, tenant_id=tenant_id, role=role, department_id=department_id)
    request.state.principal = principal
    return principal


def require_principal(principal: Principal = Depends(get_principal)) -> Principal:
    settings = get_settings()
    if not principal.user_id:
        if settings.effective_jwt_auth_enabled:
            raise HTTPException(status_code=401, detail="需要有效的访问令牌。")
        raise HTTPException(status_code=401, detail="User ID is required.")
    return principal


def require_permission(permission: str):
    """路由级权限校验：依赖 require_principal + RBAC 持久化权限点。"""

    def _dep(
        principal: Principal = Depends(require_principal),
        db: Session = Depends(get_db),
    ) -> Principal:
        from app.services.rbac import has_permission

        if not has_permission(db, tenant_id=principal.tenant_id, role=principal.role, permission=permission):
            raise HTTPException(
                status_code=403,
                detail={"error": f"缺少权限：{permission}", "code": "FORBIDDEN", "permission": permission},
            )
        return principal

    return _dep


def parse_json(raw: Any, fallback: Any = None) -> Any:
    if raw is None:
        return fallback
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(raw)
    except Exception:
        return fallback


def dumps_json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False)
