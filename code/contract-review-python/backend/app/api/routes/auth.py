from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import timedelta

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import Principal, get_principal, require_principal
from app.config import get_settings
from app.db.models import RefreshToken, User
from app.db.session import get_db
from app.services.login_guard import (
    DEFAULT_WEAK_PASSWORDS,
    assert_not_locked,
    assert_password_policy,
    check_login_rate_limit,
    clear_login_failures,
    client_ip,
    issue_login_captcha,
    register_login_failure,
    try_bootstrap_admin_password,
    verify_login_captcha,
)
from app.utils.dt import utc_now

router = APIRouter(tags=["auth"])


def hash_password(password: str, salt: str | None = None) -> str:
    """与 业务模型 authService 对齐的 pbkdf2 哈希。"""
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", str(password).encode("utf-8"), salt.encode("utf-8"), 120000, dklen=32).hex()
    return f"pbkdf2${salt}${digest}"


def verify_password(password: str, stored_hash: str | None) -> bool:
    if not stored_hash:
        return False
    if stored_hash.startswith("pbkdf2$"):
        parts = stored_hash.split("$")
        if len(parts) != 3:
            return False
        _, salt, expected = parts
        candidate = hash_password(password, salt).split("$")[2]
        if len(expected) != len(candidate):
            return False
        return hmac.compare_digest(expected, candidate)
    # 支持此前 Python 版写入的 bcrypt
    try:
        from passlib.hash import bcrypt

        return bcrypt.verify(password, stored_hash)
    except Exception:
        return False


def sanitize_user(user: User) -> dict:
    return {
        "id": user.id,
        "username": user.username,
        "display_name": user.display_name or user.username or f"用户{user.id}",
        "tenant_id": user.tenant_id or "default",
        "department_id": user.department_id,
        "role": user.role or "reviewer",
        "status": user.status or "active",
    }


def _parse_expires(value: str) -> timedelta:
    raw = (value or "8h").strip().lower()
    try:
        if raw.endswith("h"):
            return timedelta(hours=int(raw[:-1] or 8))
        if raw.endswith("m"):
            return timedelta(minutes=int(raw[:-1] or 30))
        if raw.endswith("d"):
            return timedelta(days=int(raw[:-1] or 1))
        return timedelta(hours=int(raw))
    except ValueError:
        return timedelta(hours=8)


def _token_for(user: User) -> str:
    settings = get_settings()
    payload = {
        "sub": str(user.id),
        "userId": user.id,
        "tenantId": user.tenant_id or "default",
        "departmentId": user.department_id,
        "role": user.role or "reviewer",
        "exp": utc_now() + _parse_expires(settings.jwt_expires_in),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


@router.post("/users/identify")
def identify(payload: dict, db: Session = Depends(get_db)):
    fingerprint = payload.get("fingerprintId") or payload.get("fingerprint_id") or str(uuid.uuid4())
    user = db.execute(select(User).where(User.fingerprint_id == fingerprint)).scalar_one_or_none()
    if not user:
        user = User(fingerprint_id=fingerprint, tenant_id="default", role="reviewer", display_name="访客用户")
        db.add(user)
        db.commit()
        db.refresh(user)
    return {"userId": user.id, "role": user.role, "tenantId": user.tenant_id, "displayName": user.display_name}


@router.get("/auth/captcha")
def captcha():
    """算术验证码；生产默认开启，开发可用 LOGIN_CAPTCHA_ENABLED 覆盖。"""
    settings = get_settings()
    if not settings.login_captcha_enabled_effective:
        return {"enabled": False}
    data = issue_login_captcha()
    return {"enabled": True, **data}


@router.post("/auth/login")
def login(payload: dict, request: Request, db: Session = Depends(get_db)):
    username = payload.get("username")
    password = payload.get("password")
    tenant_id = payload.get("tenant_id") or "default"
    if not username or not password:
        raise HTTPException(status_code=400, detail="用户名和密码必填")

    ip = client_ip(request)
    check_login_rate_limit(ip)
    verify_login_captcha(payload.get("captchaId") or payload.get("captcha_id"), payload.get("captchaAnswer") or payload.get("captcha_answer"))

    user = db.execute(select(User).where(User.username == username, User.tenant_id == tenant_id)).scalar_one_or_none()
    if not user or (user.status or "active") != "active":
        raise HTTPException(status_code=401, detail="用户名或密码错误")

    assert_not_locked(user)

    ok = verify_password(password, user.password_hash)
    if not ok:
        # 开发环境：早期库弱口令收敛；生产禁止
        settings = get_settings()
        if (
            settings.allow_default_admin_password_effective
            and username == "admin"
            and password in DEFAULT_WEAK_PASSWORDS
        ):
            user.password_hash = hash_password("admin123")
            db.flush()
            ok = True
        elif try_bootstrap_admin_password(db, user, password):
            ok = True
        else:
            register_login_failure(db, user)
            raise HTTPException(status_code=401, detail="用户名或密码错误")

    assert_password_policy(username, password)

    token = _token_for(user)
    refresh = secrets.token_urlsafe(48)
    db.add(
        RefreshToken(
            id=str(uuid.uuid4()),
            user_id=user.id,
            tenant_id=user.tenant_id or "default",
            token_hash=hashlib.sha256(refresh.encode()).hexdigest(),
            user_agent=request.headers.get("user-agent"),
            ip_address=ip,
            expires_at=utc_now() + timedelta(days=get_settings().refresh_token_days),
        )
    )
    user.last_login_at = utc_now()
    clear_login_failures(user)
    db.commit()
    return {
        "token": token,
        "refreshToken": refresh,
        "user": sanitize_user(user),
    }


@router.post("/auth/change-password")
def change_password(payload: dict, principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    old_password = payload.get("oldPassword") or payload.get("old_password")
    new_password = payload.get("newPassword") or payload.get("new_password")
    if not old_password or not new_password:
        raise HTTPException(status_code=400, detail="原密码与新密码必填")
    if len(str(new_password)) < 8:
        raise HTTPException(status_code=400, detail="新密码至少 8 位")
    if str(new_password) in DEFAULT_WEAK_PASSWORDS:
        raise HTTPException(status_code=400, detail="新密码不能使用系统默认弱口令")
    user = db.get(User, principal.user_id)
    if not user or (user.status or "active") != "active":
        raise HTTPException(status_code=401, detail="账号不可用")
    if not verify_password(old_password, user.password_hash):
        # 开发环境旧弱口令
        if not (
            get_settings().allow_default_admin_password_effective
            and user.username == "admin"
            and old_password in DEFAULT_WEAK_PASSWORDS
        ):
            raise HTTPException(status_code=401, detail="原密码不正确")
    user.password_hash = hash_password(str(new_password))
    user.password_changed_at = utc_now()
    clear_login_failures(user)
    db.commit()
    return {"ok": True, "message": "密码已更新"}


@router.post("/auth/refresh")
def refresh_token(payload: dict, request: Request, db: Session = Depends(get_db)):
    refresh = payload.get("refreshToken")
    if not refresh:
        raise HTTPException(status_code=400, detail="refreshToken required")
    token_hash = hashlib.sha256(refresh.encode()).hexdigest()
    row = db.execute(
        select(RefreshToken).where(RefreshToken.token_hash == token_hash, RefreshToken.revoked_at.is_(None))
    ).scalar_one_or_none()
    if not row or row.expires_at < utc_now():
        raise HTTPException(status_code=401, detail="refresh token invalid")
    user = db.get(User, row.user_id)
    if not user or (user.status or "active") != "active":
        raise HTTPException(status_code=401, detail="user missing")
    row.revoked_at = utc_now()
    new_refresh = secrets.token_urlsafe(48)
    db.add(
        RefreshToken(
            id=str(uuid.uuid4()),
            user_id=user.id,
            tenant_id=user.tenant_id or "default",
            token_hash=hashlib.sha256(new_refresh.encode()).hexdigest(),
            user_agent=request.headers.get("user-agent"),
            ip_address=request.client.host if request.client else None,
            expires_at=utc_now() + timedelta(days=get_settings().refresh_token_days),
        )
    )
    db.commit()
    return {
        "token": _token_for(user),
        "refreshToken": new_refresh,
        "user": sanitize_user(user),
    }


@router.get("/auth/me")
def me(principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    user = db.get(User, principal.user_id)
    if not user or (user.status or "active") != "active":
        raise HTTPException(status_code=401, detail="账号不可用。")
    return {"user": sanitize_user(user)}


@router.post("/auth/logout")
def logout(payload: dict | None = None, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    refresh = (payload or {}).get("refreshToken")
    if refresh:
        token_hash = hashlib.sha256(refresh.encode()).hexdigest()
        row = db.execute(select(RefreshToken).where(RefreshToken.token_hash == token_hash)).scalar_one_or_none()
        if row:
            row.revoked_at = utc_now()
            db.commit()
    return {"ok": True}


