"""写操作审计中间件：POST/PUT/PATCH/DELETE 自动写入 audit_logs。"""

from __future__ import annotations

import json
import time
import uuid
from typing import Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.db.models import AuditLog
from app.db.session import get_session_factory

_WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
_SKIP_PREFIXES = (
    "/api/system/health",
    "/api/auth/login",
    "/api/auth/refresh",
    "/docs",
    "/openapi.json",
    "/redoc",
)


class AuditMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:16]
        request.state.request_id = request_id
        started = time.perf_counter()
        response: Response | None = None
        error: Exception | None = None
        try:
            response = await call_next(request)
            return response
        except Exception as exc:  # pragma: no cover - bubbled by FastAPI
            error = exc
            raise
        finally:
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            if response is not None:
                response.headers["X-Request-ID"] = request_id
            path = request.url.path
            method = request.method.upper()
            if method in _WRITE_METHODS and not any(path.startswith(p) for p in _SKIP_PREFIXES):
                status_code = response.status_code if response is not None else 500
                _persist_audit(request, request_id, method, path, status_code, elapsed_ms, error)


def _persist_audit(
    request: Request,
    request_id: str,
    method: str,
    path: str,
    status_code: int,
    elapsed_ms: int,
    error: Exception | None,
) -> None:
    try:
        principal = getattr(request.state, "principal", None)
        user_id = getattr(principal, "user_id", None) if principal else None
        tenant_id = getattr(principal, "tenant_id", None) if principal else None
        role = getattr(principal, "role", None) if principal else None
        if user_id is None:
            header_uid = request.headers.get("X-User-ID") or request.headers.get("x-user-id")
            if header_uid and str(header_uid).isdigit():
                user_id = int(header_uid)
        tenant_id = tenant_id or request.headers.get("X-Tenant-ID") or "default"
        client = request.client.host if request.client else None
        user_agent = (request.headers.get("user-agent") or "")[:512] or None
        detail = {
            "method": method,
            "path": path,
            "status": status_code,
            "elapsed_ms": elapsed_ms,
            "role": role,
            "error": str(error) if error else None,
        }
        parts = [p for p in path.strip("/").split("/") if p]
        resource_type = parts[1] if len(parts) >= 2 and parts[0] == "api" else (parts[0] if parts else "api")
        resource_id = None
        for part in parts[2:]:
            if part.isdigit():
                resource_id = part
                break
        db = get_session_factory()()
        try:
            db.add(
                AuditLog(
                    tenant_id=str(tenant_id),
                    user_id=user_id,
                    actor_role=role,
                    action=f"{method} {path}",
                    resource_type=resource_type,
                    resource_id=resource_id,
                    request_id=request_id,
                    ip_address=client,
                    user_agent=user_agent,
                    detail=detail,
                )
            )
            db.commit()
        finally:
            db.close()
    except Exception as exc:
        print(f"[audit] skip write: {exc}")
