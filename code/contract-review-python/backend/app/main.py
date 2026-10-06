from __future__ import annotations

from contextlib import asynccontextmanager

import socketio
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.errors import register_exception_handlers
from app.api.routes import (
    approvals,
    audit,
    auth,
    business,
    contracts,
    knowledge,
    organization,
    qa,
    risk_control,
    risks,
    standards,
    system,
    templates,
)
from app.config import get_settings
from app.db.session import ensure_schema, get_session_factory
from app.middleware.audit import AuditMiddleware
from app.services.analysis.job import set_progress_emitter
from app.services.rag.knowledge import ensure_seed_knowledge


def _principal_from_socket_token(token: str | None):
    if not token:
        return None
    settings = get_settings()
    try:
        import jwt

        payload = jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])
        uid = payload.get("sub") or payload.get("userId")
        if uid is None or not str(uid).isdigit():
            return None
        from app.api.deps import Principal

        return Principal(
            user_id=int(uid),
            tenant_id=payload.get("tenantId") or "default",
            role=payload.get("role") or "reviewer",
            department_id=payload.get("departmentId"),
        )
    except Exception:
        return None


def _parse_socket_token(environ, auth) -> str | None:
    if isinstance(auth, dict):
        for key in ("token", "accessToken", "access_token"):
            if auth.get(key):
                return str(auth[key])
    query = environ.get("QUERY_STRING") or ""
    for part in query.split("&"):
        if part.startswith("token="):
            return part.split("=", 1)[1]
    return None


def create_app() -> FastAPI:
    settings = get_settings()
    if settings.is_production:
        from app.services.access import validate_production_secrets

        secret_issues = validate_production_secrets()
        for issue in secret_issues:
            print(f"[startup][SECURITY] {issue}")
        if secret_issues:
            # 生产弱 secret 直接拒绝启动，避免带着默认密钥上线
            raise RuntimeError("生产环境密钥校验失败: " + "; ".join(secret_issues))

    sio = socketio.AsyncServer(async_mode="asgi", cors_allowed_origins=settings.cors_origin_list)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        try:
            ensure_schema()
        except Exception as exc:
            print(f"[startup] ensure_schema skipped: {exc}")
        try:
            from app.services.analysis.job import recover_stale_analysis_jobs

            recover_stale_analysis_jobs()
        except Exception as exc:
            print(f"[startup] recover_stale_analysis_jobs skipped: {exc}")
        db = get_session_factory()()
        try:
            ensure_seed_knowledge(db)
        except Exception as exc:
            print(f"[startup] ensure_seed_knowledge skipped: {exc}")
        try:
            from app.services.rbac import ensure_default_role_permissions

            ensure_default_role_permissions(db)
        except Exception as exc:
            print(f"[startup] ensure_default_role_permissions skipped: {exc}")
        finally:
            db.close()

        def emitter(contract_id: int, event: dict):
            try:
                import asyncio

                loop = getattr(app.state, "loop", None)
                if loop and loop.is_running():
                    asyncio.run_coroutine_threadsafe(
                        sio.emit("analysis-progress", event, room=f"contract-{contract_id}"), loop
                    )
            except Exception as exc:
                print(f"[sio] emit skip: {exc}")

        set_progress_emitter(emitter)
        yield

    app = FastAPI(title="Contract Review AI (Python)", version="1.0.0", lifespan=lifespan)
    origins = settings.cors_origin_list
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(AuditMiddleware)
    register_exception_handlers(app)

    for module in (
        auth,
        contracts,
        approvals,
        risks,
        system,
        knowledge,
        templates,
        standards,
        qa,
        business,
        risk_control,
        organization,
        audit,
    ):
        app.include_router(module.router, prefix="/api")

    @sio.event
    async def connect(sid, environ, auth):
        settings = get_settings()
        token = _parse_socket_token(environ, auth)
        principal = _principal_from_socket_token(token)
        if settings.is_production and not principal:
            return False
        if settings.effective_jwt_auth_enabled and not settings.is_production and not principal:
            # 开发可匿名连接，但不能 join 合同房间（见 join_contract）
            await sio.save_session(sid, {"anonymous": True})
            return True
        if principal:
            await sio.save_session(
                sid,
                {
                    "user_id": principal.user_id,
                    "tenant_id": principal.tenant_id,
                    "role": principal.role,
                },
            )
            return True
        await sio.save_session(sid, {"anonymous": True})
        return True

    @sio.event
    async def join_contract(sid, data):
        session = await sio.get_session(sid)
        if session.get("anonymous") and get_settings().is_production:
            return {"ok": False, "error": "forbidden"}
        user_id = session.get("user_id")
        if not user_id:
            if get_settings().effective_jwt_auth_enabled:
                return {"ok": False, "error": "auth_required"}
            return {"ok": False, "error": "auth_required"}

        contract_id = data if not isinstance(data, dict) else data.get("contractId") or data.get("contract_id")
        if contract_id is None:
            return {"ok": False, "error": "contract_required"}
        try:
            cid = int(contract_id)
        except (TypeError, ValueError):
            return {"ok": False, "error": "invalid_contract"}

        from app.api.deps import Principal
        from app.db.models import Contract
        from app.services.access import can_access_contract

        principal = Principal(
            user_id=int(user_id),
            tenant_id=session.get("tenant_id") or "default",
            role=session.get("role") or "reviewer",
        )
        db = get_session_factory()()
        try:
            contract = db.get(Contract, cid)
            if not can_access_contract(contract, principal):
                return {"ok": False, "error": "forbidden"}
        finally:
            db.close()

        await sio.enter_room(sid, f"contract-{cid}")
        return {"ok": True, "contractId": cid}

    @sio.on("join-contract")
    async def join_contract_hyphen(sid, data):
        return await join_contract(sid, data)

    asgi_app = socketio.ASGIApp(sio, other_asgi_app=app)
    app.state.sio = sio
    app.state.asgi_app = asgi_app
    return app


app = create_app()
# Uvicorn target: when using socket.io, prefer `app.state.asgi_app` via custom entry
# For simplicity tests import `app` FastAPI object; production uses socket_app
socket_app = app.state.asgi_app
