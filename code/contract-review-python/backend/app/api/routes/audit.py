"""审计日志相关路由。"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import PlainTextResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import Principal, require_principal
from app.db.models import AuditLog
from app.db.session import get_db

router = APIRouter(tags=["audit"])


@router.get("/audit/logs")
def audit_logs(principal: Principal = Depends(require_principal), db: Session = Depends(get_db), format: str | None = None):
    rows = (
        db.execute(select(AuditLog).where(AuditLog.tenant_id == principal.tenant_id).order_by(AuditLog.created_at.desc()).limit(100))
        .scalars()
        .all()
    )
    items = [
        {
            "id": r.id,
            "action": r.action,
            "resource_type": r.resource_type,
            "resource_id": r.resource_id,
            "user_id": r.user_id,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]
    if format == "csv":
        lines = ["id,action,resource_type,resource_id,user_id"] + [
            f"{i['id']},{i['action']},{i['resource_type']},{i['resource_id']},{i['user_id']}" for i in items
        ]
        return PlainTextResponse("\n".join(lines), media_type="text/csv")
    return {"items": items}
