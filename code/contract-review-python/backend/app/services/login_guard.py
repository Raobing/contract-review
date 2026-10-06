"""登录失败锁定、IP 限流与算术验证码。"""

from __future__ import annotations

import random
import secrets
import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import User
from app.utils.dt import utc_now

DEFAULT_WEAK_PASSWORDS = frozenset({"admin123", "Admin@123456"})

_ip_hits: dict[str, deque[float]] = defaultdict(deque)
_ip_lock = threading.Lock()
_captcha_store: dict[str, tuple[int, float]] = {}
_captcha_lock = threading.Lock()


def client_ip(request) -> str:
    forwarded = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    if forwarded:
        return forwarded
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def check_login_rate_limit(ip: str) -> None:
    settings = get_settings()
    limit = max(1, int(settings.login_rate_limit_per_minute or 20))
    now = time.time()
    window = 60.0
    with _ip_lock:
        q = _ip_hits[ip]
        while q and now - q[0] > window:
            q.popleft()
        if len(q) >= limit:
            raise HTTPException(
                status_code=429,
                detail={"error": "登录尝试过于频繁，请稍后再试。", "code": "LOGIN_RATE_LIMITED"},
            )
        q.append(now)


def assert_not_locked(user: User) -> None:
    if user.locked_until and user.locked_until > utc_now():
        raise HTTPException(
            status_code=423,
            detail={
                "error": "账号已临时锁定，请稍后再试。",
                "code": "ACCOUNT_LOCKED",
                "lockedUntil": user.locked_until.isoformat(),
            },
        )


def register_login_failure(db: Session, user: User) -> None:
    settings = get_settings()
    max_failures = max(1, int(settings.login_max_failures or 5))
    lock_minutes = max(1, int(settings.login_lock_minutes or 15))
    user.failed_login_count = int(user.failed_login_count or 0) + 1
    if user.failed_login_count >= max_failures:
        from datetime import timedelta

        user.locked_until = utc_now() + timedelta(minutes=lock_minutes)
    db.commit()


def clear_login_failures(user: User) -> None:
    user.failed_login_count = 0
    user.locked_until = None


def assert_password_policy(username: str, password: str) -> None:
    """生产默认禁止使用内置弱口令登录。"""
    settings = get_settings()
    if password not in DEFAULT_WEAK_PASSWORDS:
        return
    if settings.allow_default_admin_password_effective:
        return
    raise HTTPException(
        status_code=403,
        detail={
            "error": "禁止使用默认管理员密码，请先修改密码或配置允许策略。",
            "code": "DEFAULT_PASSWORD_FORBIDDEN",
            "username": username,
        },
    )


def issue_login_captcha() -> dict:
    a = random.randint(1, 9)
    b = random.randint(1, 9)
    captcha_id = secrets.token_hex(8)
    with _captcha_lock:
        # 清理过期
        now = time.time()
        expired = [k for k, (_, ts) in _captcha_store.items() if now - ts > 300]
        for k in expired:
            _captcha_store.pop(k, None)
        _captcha_store[captcha_id] = (a + b, now)
    return {"captchaId": captcha_id, "question": f"{a} + {b} = ?", "expiresIn": 300}


def verify_login_captcha(captcha_id: str | None, answer) -> None:
    settings = get_settings()
    if not settings.login_captcha_enabled_effective:
        return
    if not captcha_id:
        raise HTTPException(
            status_code=400,
            detail={"error": "需要验证码", "code": "CAPTCHA_REQUIRED"},
        )
    try:
        ans = int(str(answer).strip())
    except Exception as exc:
        raise HTTPException(
            status_code=400,
            detail={"error": "验证码答案无效", "code": "CAPTCHA_INVALID"},
        ) from exc
    with _captcha_lock:
        row = _captcha_store.pop(str(captcha_id), None)
    if not row:
        raise HTTPException(
            status_code=400,
            detail={"error": "验证码已失效，请刷新", "code": "CAPTCHA_EXPIRED"},
        )
    expected, ts = row
    if time.time() - ts > 300 or ans != expected:
        raise HTTPException(
            status_code=400,
            detail={"error": "验证码错误", "code": "CAPTCHA_WRONG"},
        )


def try_bootstrap_admin_password(db: Session, user: User, password: str) -> bool:
    """若配置了 BOOTSTRAP_ADMIN_PASSWORD 且匹配，则写入新哈希并放行。"""
    settings = get_settings()
    bootstrap = (settings.bootstrap_admin_password or "").strip()
    if not bootstrap or password != bootstrap:
        return False
    if (user.username or "") != "admin":
        return False
    from app.api.routes.auth import hash_password

    user.password_hash = hash_password(bootstrap)
    user.password_changed_at = utc_now()
    clear_login_failures(user)
    db.flush()
    return True
