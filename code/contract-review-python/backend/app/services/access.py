"""租户/归属访问控制与签名下载令牌。"""

from __future__ import annotations

import hashlib
import hmac
import time
from typing import Any
from urllib.parse import urlparse

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.api.deps import Principal
from app.config import get_settings
from app.db.models import Contract


def can_access_contract(contract: Contract | None, principal: Principal | None) -> bool:
    if not contract or not principal or not principal.user_id:
        return False
    if contract.tenant_id and contract.tenant_id != (principal.tenant_id or "default"):
        return False
    if principal.role in {"admin", "legal_manager"}:
        return True
    if contract.user_id is None:
        return True
    return int(contract.user_id) == int(principal.user_id)


def require_contract_access(db: Session, contract_id: int, principal: Principal) -> Contract:
    contract = db.get(Contract, contract_id)
    if not can_access_contract(contract, principal):
        raise HTTPException(status_code=404, detail="Contract not found.")
    assert contract is not None
    return contract


def require_tenant_row(row: Any, principal: Principal, *, entity: str = "resource"):
    if not row:
        raise HTTPException(status_code=404, detail=f"{entity} not found.")
    tenant = getattr(row, "tenant_id", None)
    if tenant is not None and tenant != (principal.tenant_id or "default"):
        raise HTTPException(status_code=404, detail=f"{entity} not found.")
    return row


def sign_document_access(document_key: str, *, ttl_seconds: int = 3600) -> str:
    settings = get_settings()
    exp = int(time.time()) + max(60, ttl_seconds)
    msg = f"{document_key}.{exp}".encode("utf-8")
    sig = hmac.new(settings.jwt_secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()
    return f"{exp}.{sig}"


def verify_document_access(document_key: str, token: str | None) -> bool:
    if not token or "." not in token:
        return False
    exp_s, sig = token.split(".", 1)
    try:
        exp = int(exp_s)
    except ValueError:
        return False
    if exp < int(time.time()):
        return False
    settings = get_settings()
    msg = f"{document_key}.{exp}".encode("utf-8")
    expected = hmac.new(settings.jwt_secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, sig)


def _callback_allowed_endpoints() -> set[tuple[str, int | None]]:
    """(hostname, port|None) — port None 表示不限制端口。"""
    settings = get_settings()
    endpoints: set[tuple[str, int | None]] = set()
    for raw in (settings.onlyoffice_url, settings.app_host):
        try:
            p = urlparse(raw)
            if p.hostname:
                endpoints.add((p.hostname.lower(), p.port))
        except Exception:
            pass
    extra = (settings.onlyoffice_callback_allowlist or "").strip()
    if extra:
        for part in extra.split(","):
            host = part.strip().lower()
            if host:
                endpoints.add((host, None))
    return endpoints


def is_callback_url_allowed(url: str) -> bool:
    """OnlyOffice 回写 URL 白名单：仅允许显式配置的主机（及可选 ONLYOFFICE_CALLBACK_ALLOWLIST）。"""
    try:
        parsed = urlparse(url)
    except Exception:
        return False
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    port = parsed.port
    for allowed_host, allowed_port in _callback_allowed_endpoints():
        if host != allowed_host:
            continue
        if allowed_port is None or allowed_port == port:
            return True
    return False


def download_onlyoffice_callback_file(url: str) -> bytes:
    """从白名单 URL 下载文档：短超时、限大小、禁止跳转到非白名单。"""
    from urllib.parse import urljoin

    import httpx

    settings = get_settings()
    max_bytes = max(1, int(settings.onlyoffice_callback_download_max_mb or 50)) * 1024 * 1024
    timeout = max(3.0, float(settings.onlyoffice_callback_download_timeout_sec or 15.0))
    current = url
    for _ in range(5):
        if not is_callback_url_allowed(current):
            raise HTTPException(status_code=400, detail="回调 URL 不在白名单。")
        with httpx.Client(timeout=timeout, follow_redirects=False) as client:
            resp = client.get(current)
            if resp.status_code in {301, 302, 303, 307, 308}:
                location = resp.headers.get("location")
                if not location:
                    raise HTTPException(status_code=400, detail="非法重定向。")
                current = urljoin(str(resp.url), location)
                continue
            resp.raise_for_status()
            body = resp.content
            if len(body) > max_bytes:
                raise HTTPException(status_code=413, detail="OnlyOffice 回调文件过大。")
            return body
    raise HTTPException(status_code=400, detail="回调下载重定向次数过多。")


def verify_onlyoffice_token(authorization: str | None, payload: dict | None) -> bool:
    """校验 OnlyOffice JWT（Authorization Bearer 或 body.token）。"""
    settings = get_settings()
    token = None
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1].strip()
    if not token and isinstance(payload, dict):
        token = payload.get("token")
    if not token:
        # 开发可放宽；生产必须有 token
        return not settings.is_production and not settings.effective_jwt_auth_enabled
    try:
        import jwt

        jwt.decode(token, settings.onlyoffice_jwt_secret, algorithms=["HS256"])
        return True
    except Exception:
        return False


WEAK_SECRET_MARKERS = (
    "change-me",
    "dev-local",
    "secret",
    "1234",
    "password",
    "onlyoffice",
)


def validate_production_secrets() -> list[str]:
    settings = get_settings()
    if not settings.is_production:
        return []
    issues: list[str] = []
    jwt_secret = (settings.jwt_secret or "").strip().lower()
    oo_secret = (settings.onlyoffice_jwt_secret or "").strip().lower()
    if not jwt_secret:
        issues.append("JWT_SECRET 未配置，生产环境必须设置。")
    if not oo_secret:
        issues.append("ONLYOFFICE_JWT_SECRET 未配置，生产环境必须设置。")
    if len(settings.jwt_secret or "") < 24 or any(m in jwt_secret for m in WEAK_SECRET_MARKERS):
        issues.append("JWT_SECRET 过弱或为默认值，生产环境必须更换为高强度随机串。")
    if len(settings.onlyoffice_jwt_secret or "") < 16 or any(m in oo_secret for m in WEAK_SECRET_MARKERS):
        issues.append("ONLYOFFICE_JWT_SECRET 过弱或为默认值，生产环境必须更换。")
    if (settings.cors_origins or "").strip() == "*":
        issues.append("生产环境 CORS_ORIGINS 不能为 *。")
    if settings.allow_default_admin_password_effective:
        issues.append("生产环境仍允许默认管理员弱口令（ALLOW_DEFAULT_ADMIN_PASSWORD），存在风险。")
    return issues
