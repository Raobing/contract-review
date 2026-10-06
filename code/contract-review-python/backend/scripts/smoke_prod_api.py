#!/usr/bin/env python
"""生产模式 API smoke：JWT 强制、无 JWT 401、验证码、主链路、LLM mock 禁用。

用法：先以生产配置启动后端（建议独立端口 3001），再：
  python scripts/smoke_prod_api.py http://127.0.0.1:3001
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:3001"


def call(method: str, path: str, *, headers=None, body=None):
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        f"{BASE}{path}",
        data=data,
        method=method,
        headers={"Content-Type": "application/json", **(headers or {})},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        try:
            payload = json.loads(raw) if raw else {}
        except Exception:
            payload = {"raw": raw}
        return exc.code, payload


def _solve_captcha(question: str) -> int | None:
    m = re.search(r"(\d+)\s*\+\s*(\d+)", question or "")
    if not m:
        return None
    return int(m.group(1)) + int(m.group(2))


def _login() -> tuple[int, dict]:
    captcha_id = None
    captcha_answer = None
    code, cap = call("GET", "/api/auth/captcha")
    if code == 200 and cap.get("enabled"):
        captcha_id = cap.get("captchaId")
        captcha_answer = _solve_captcha(str(cap.get("question") or ""))
        if captcha_answer is None:
            return 400, {"error": "cannot_parse_captcha", "cap": cap}

    candidates = [
        os.environ.get("BOOTSTRAP_ADMIN_PASSWORD") or "",
        os.environ.get("SMOKE_ADMIN_PASSWORD") or "",
        "admin123",
        "Admin@123456",
    ]
    last = (0, {})
    for pwd in [p for p in candidates if p]:
        body = {"username": "admin", "password": pwd}
        if captcha_id is not None:
            body["captchaId"] = captcha_id
            body["captchaAnswer"] = captcha_answer
            # 每次登录消耗验证码，失败需重新领取
            code, cap = call("GET", "/api/auth/captcha")
            if code == 200 and cap.get("enabled"):
                body["captchaId"] = cap.get("captchaId")
                body["captchaAnswer"] = _solve_captcha(str(cap.get("question") or ""))
        last = call("POST", "/api/auth/login", body=body)
        if last[0] == 200 and last[1].get("token"):
            return last
    return last


def main() -> int:
    failed = []

    code, health = call("GET", "/api/system/health")
    if code != 200:
        failed.append(("health", code, health))
    else:
        vs = (health.get("checks") or {}).get("vector_store")
        if not vs or vs == "unknown":
            failed.append(("health.vector_store", code, health.get("checks")))

    # 无 JWT 仅 X-User-ID 应 401（生产策略）
    code, denied = call("GET", "/api/organization/roles", headers={"X-User-ID": "1"})
    if code != 401:
        failed.append(("no_jwt_should_401", code, denied))

    code, login = _login()
    if code != 200 or not login.get("token"):
        failed.append(("login", code, login))
        print(json.dumps({"ok": False, "mode": "production-smoke", "base": BASE, "failed": failed}, ensure_ascii=True, indent=2))
        return 1

    headers = {"Authorization": f"Bearer {login['token']}"}
    for path in (
        "/api/organization/roles",
        "/api/system/metrics",
        "/api/system/config-check",
        "/api/knowledge/vector-status",
        "/api/contracts",
    ):
        c, payload = call("GET", path, headers=headers)
        if c != 200:
            failed.append((path, c, payload))

    code, cfg = call("GET", "/api/system/config-check", headers=headers)
    if code == 200:
        if cfg.get("allowLlmMock") is True:
            failed.append(("allowLlmMock_should_be_false_in_prod", code, cfg))
        if not cfg.get("jwtAuthEnabled"):
            failed.append(("jwtAuthEnabled_should_be_true", code, cfg))

    ok = not failed
    print(json.dumps({"ok": ok, "mode": "production-smoke", "base": BASE, "failed": failed}, ensure_ascii=True, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
