#!/usr/bin/env python
"""本地 API smoke：覆盖修复计划迭代 1 的主要契约接口。"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:3000"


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


def main() -> int:
    failed = []

    status, health = call("GET", "/api/system/health")
    if status != 200 or health.get("status") not in {"ok", "degraded"}:
        failed.append(("health", status, health))

    status, login = call("POST", "/api/auth/login", body={"username": "admin", "password": "admin123"})
    if status != 200:
        status, login = call("POST", "/api/auth/login", body={"username": "admin", "password": "Admin@123456"})
    if status != 200 or not login.get("token"):
        failed.append(("login", status, login))
        print(json.dumps({"ok": False, "failed": failed}, ensure_ascii=False, indent=2))
        return 1

    headers = {
        "Authorization": f"Bearer {login['token']}",
        "X-User-ID": str(login.get("user", {}).get("id") or 1),
    }

    checks = [
        ("GET", "/api/knowledge/list?page=1&pageSize=8", ("total", "page", "pageSize", "items")),
        ("GET", "/api/templates?page=1&page_size=20", ("total", "page", "page_size", "items")),
        ("GET", "/api/standards", ("items",)),
        ("GET", "/api/risk-control/dashboard", ("metrics", "byLevel", "byConclusion")),
        ("GET", "/api/system/metrics", ("timestamp", "runtime", "business")),
        ("GET", "/api/system/config-check", ("status", "stdout")),
        ("GET", "/api/contracts", None),
    ]
    for method, path, keys in checks:
        code, payload = call(method, path, headers=headers)
        if code != 200:
            failed.append((path, code, payload))
            continue
        if keys:
            missing = [k for k in keys if k not in payload]
            if missing:
                failed.append((path, code, {"missing": missing, "keys": list(payload.keys())}))
        if path.startswith("/api/contracts") and not isinstance(payload, list):
            failed.append((path, code, {"error": "contracts should return array", "type": type(payload).__name__}))

    ok = not failed
    print(json.dumps({"ok": ok, "base": BASE, "failed": failed}, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
