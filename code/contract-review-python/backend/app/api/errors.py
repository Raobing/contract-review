from __future__ import annotations

import uuid
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


def error_body(message: str, *, code: str = "ERROR", status_code: int = 400, request_id: str | None = None, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    body: dict[str, Any] = {
        "error": message,
        "code": code,
        "requestId": request_id or uuid.uuid4().hex,
    }
    if extra:
        body.update(extra)
    # 兼容仍读取 detail 的调用方
    body["detail"] = message
    return body


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(HTTPException)
    async def http_exception_handler(request: Request, exc: HTTPException):
        request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
        detail = exc.detail
        if isinstance(detail, dict):
            message = str(detail.get("error") or detail.get("detail") or detail.get("message") or "请求失败")
            code = str(detail.get("code") or f"HTTP_{exc.status_code}")
            body = error_body(message, code=code, status_code=exc.status_code, request_id=request_id)
            for k, v in detail.items():
                if k not in body:
                    body[k] = v
        else:
            body = error_body(str(detail), code=f"HTTP_{exc.status_code}", status_code=exc.status_code, request_id=request_id)
        return JSONResponse(status_code=exc.status_code, content=body)

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
        body = error_body("请求参数校验失败", code="VALIDATION_ERROR", request_id=request_id, extra={"errors": exc.errors()})
        return JSONResponse(status_code=422, content=body)
