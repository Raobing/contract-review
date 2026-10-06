"""知识库相关路由。"""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import PlainTextResponse, StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import Principal, require_permission, require_user_id
from app.db.models import VectorDocument
from app.db.session import get_db
from app.services.domain_services import list_knowledge_documents, serialize_knowledge_doc
from app.services.rag.knowledge import ensure_seed_knowledge, get_relevant_knowledge

router = APIRouter(tags=["knowledge"])


@router.get("/knowledge/search")
def knowledge_search(q: str, request: Request, db: Session = Depends(get_db)):
    require_user_id(request)
    ensure_seed_knowledge(db)
    items = get_relevant_knowledge(db, q, limit=8)
    return {"items": items}


@router.get("/knowledge/list")
def knowledge_list(
    request: Request,
    db: Session = Depends(get_db),
    page: int = 1,
    pageSize: int = 10,
    page_size: int | None = None,
    q: str = "",
    query: str = "",
    type: str = "",
    source_type: str = "",
    law_status: str = "",
):
    require_user_id(request)
    return list_knowledge_documents(
        db,
        page=page,
        page_size=page_size or pageSize,
        q=q or query,
        source_type=source_type or type,
        law_status=law_status,
    )


@router.post("/knowledge/import")
def knowledge_import(
    payload: dict,
    principal: Principal = Depends(require_permission("knowledge:write")),
    db: Session = Depends(get_db),
):
    laws = payload.get("laws") or []
    tenant_id = principal.tenant_id or "default"
    for law in laws:
        db.add(
            VectorDocument(
                tenant_id=tenant_id,
                source_type="law",
                title=law.get("title") or "未命名",
                content=law.get("content") or "",
                source_id=law.get("id"),
                category=law.get("category") or law.get("title"),
                law_status="现行",
            )
        )
    db.commit()
    return {"imported": len(laws)}


@router.post("/knowledge/batch-import")
async def knowledge_batch_import(
    file: UploadFile = File(...),
    principal: Principal = Depends(require_permission("knowledge:write")),
    db: Session = Depends(get_db),
):
    content = (await file.read()).decode("utf-8", errors="ignore")
    db.add(
        VectorDocument(
            tenant_id=principal.tenant_id or "default",
            source_type="law",
            title=file.filename or "import",
            content=content[:5000],
            category=file.filename or "import",
            law_status="现行",
        )
    )
    db.commit()
    return {"imported": 1}


@router.delete("/knowledge")
def knowledge_delete_batch(
    payload: dict,
    principal: Principal = Depends(require_permission("knowledge:write")),
    db: Session = Depends(get_db),
):
    tenant_id = principal.tenant_id or "default"
    ids = payload.get("ids") or []
    source_ids = payload.get("source_ids") or []
    source_type = payload.get("source_type")
    rows = []
    if ids:
        rows.extend(
            db.execute(
                select(VectorDocument).where(VectorDocument.id.in_(ids), VectorDocument.tenant_id == tenant_id)
            ).scalars().all()
        )
    if source_ids:
        rows.extend(
            db.execute(
                select(VectorDocument).where(
                    VectorDocument.source_id.in_(source_ids), VectorDocument.tenant_id == tenant_id
                )
            ).scalars().all()
        )
    if source_type:
        rows.extend(
            db.execute(
                select(VectorDocument).where(
                    VectorDocument.source_type == source_type, VectorDocument.tenant_id == tenant_id
                )
            ).scalars().all()
        )
    deleted = 0
    seen = set()
    for row in rows:
        if row and row.id not in seen:
            seen.add(row.id)
            db.delete(row)
            deleted += 1
    db.commit()
    return {"deleted": deleted}


@router.delete("/knowledge/{doc_id}")
def knowledge_delete(
    doc_id: int,
    principal: Principal = Depends(require_permission("knowledge:write")),
    db: Session = Depends(get_db),
):
    tenant_id = principal.tenant_id or "default"
    row = db.execute(
        select(VectorDocument).where(VectorDocument.id == doc_id, VectorDocument.tenant_id == tenant_id)
    ).scalar_one_or_none()
    if row:
        db.delete(row)
        db.commit()
    return {"deleted": True}


@router.get("/knowledge/template")
def knowledge_template(type: str = "law"):
    if type == "case":
        return PlainTextResponse('{"title":"案例标题","content":"..."}', media_type="application/json")
    return PlainTextResponse("# 法律名称\n## 条款\n正文", media_type="text/markdown")


@router.get("/knowledge/vector-status")
def vector_status(
    principal: Principal = Depends(require_permission("knowledge:read")),
    db: Session = Depends(get_db),
):
    from app.services.rag.vector_store import get_vector_status

    ensure_seed_knowledge(db)
    n = db.execute(select(VectorDocument.id)).scalars().all()
    pg_count = len(list(n))
    status = get_vector_status()
    if status.get("store") == "local":
        status["documents"] = pg_count
        status["hasData"] = pg_count > 0
    status["pgDocuments"] = pg_count
    return status


@router.post("/knowledge/rebuild")
def rebuild_knowledge_vectors(
    principal: Principal = Depends(require_permission("knowledge:write")),
    db: Session = Depends(get_db),
):
    from app.config import get_settings
    from app.db.models import SystemJob
    from app.api.deps import dumps_json
    from app.services.rag.vector_store import MilvusStore

    user_id = principal.user_id
    ensure_seed_knowledge(db)
    docs = db.execute(select(VectorDocument).order_by(VectorDocument.id.asc())).scalars().all()
    total = len(docs)
    settings = get_settings()
    job = SystemJob(
        tenant_id=principal.tenant_id or "default",
        type="knowledge_rebuild",
        status="running",
        progress=0,
        payload=dumps_json({"userId": user_id, "total": total, "store": settings.vector_store}),
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    job_id = job.id

    def gen():
        from app.db.session import get_session_factory

        session = get_session_factory()()
        try:
            row = session.get(SystemJob, job_id)
            if settings.vector_store == "milvus":
                store = MilvusStore()
                for event in store.rebuild_from_documents(docs, batch_size=16):
                    event["jobId"] = job_id
                    if row:
                        current = int(event.get("current") or 0)
                        row.progress = int((current / total) * 100) if total else 100
                        if event.get("phase") == "complete":
                            row.status = "completed"
                            row.progress = 100
                            row.result = dumps_json(event)
                        elif event.get("phase") == "error":
                            row.status = "failed"
                            row.error_message = event.get("message")
                        session.commit()
                    yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
            else:
                events = [
                    {"phase": "sync_start", "message": "开始重建本地知识索引", "current": 0, "total": total, "store": "local", "jobId": job_id},
                    {"phase": "sync_documents", "message": "正在同步知识文档", "current": total, "total": total, "store": "local", "jobId": job_id},
                    {"phase": "complete", "message": "知识索引已同步", "synced": total, "total": total, "store": "local", "jobId": job_id, "current": total},
                ]
                for event in events:
                    if row:
                        row.progress = 100 if event["phase"] == "complete" else 50
                        if event["phase"] == "complete":
                            row.status = "completed"
                            row.result = dumps_json(event)
                        session.commit()
                    yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        except Exception as exc:
            if row:
                row.status = "failed"
                row.error_message = str(exc)
                session.commit()
            yield f"data: {json.dumps({'phase': 'error', 'message': str(exc), 'jobId': job_id}, ensure_ascii=False)}\n\n"
        finally:
            session.close()

    return StreamingResponse(gen(), media_type="text/event-stream")


@router.get("/knowledge/laws")
def list_laws(request: Request, db: Session = Depends(get_db)):
    require_user_id(request)
    ensure_seed_knowledge(db)
    rows = (
        db.execute(select(VectorDocument).where(VectorDocument.source_type == "law").order_by(VectorDocument.title.asc()))
        .scalars()
        .all()
    )
    grouped = {}
    for row in rows:
        item = grouped.setdefault(
            row.title,
            {
                "title": row.title,
                "current_version": row.source_id or row.clause_id or "local",
                "effective_date": None,
                "status": row.law_status,
                "synced_at": row.created_at.isoformat() if row.created_at else None,
                "clause_count": 0,
            },
        )
        item["clause_count"] += 1
    return {"data": list(grouped.values()), "items": list(grouped.values())}


@router.get("/knowledge/laws/versions")
def law_versions(title: str, request: Request, db: Session = Depends(get_db)):
    require_user_id(request)
    rows = (
        db.execute(select(VectorDocument).where(VectorDocument.source_type == "law", VectorDocument.title == title))
        .scalars()
        .all()
    )
    return {
        "items": [
            {
                "title": r.title,
                "version": r.source_id or r.clause_id or "local",
                "status": r.law_status,
                "synced_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]
    }


@router.post("/knowledge/laws/sync")
def sync_law(payload: dict, request: Request, db: Session = Depends(get_db)):
    from pathlib import Path

    from app.api.deps import get_principal
    from app.config import get_settings
    from app.services.rbac import has_permission
    from app.utils.dt import utc_now

    principal = get_principal(
        request=request,
        db=db,
        x_user_id=request.headers.get("X-User-ID"),
        x_tenant_id=request.headers.get("X-Tenant-ID"),
        authorization=request.headers.get("Authorization"),
    )
    if not principal.user_id:
        raise HTTPException(status_code=401, detail="User ID is required.")
    if not has_permission(db, tenant_id=principal.tenant_id, role=principal.role, permission="knowledge:write"):
        raise HTTPException(status_code=403, detail={"error": "缺少权限：knowledge:write", "code": "FORBIDDEN"})
    title = payload.get("title") or payload.get("name") or "未命名法律"
    content = payload.get("content") or payload.get("text") or ""
    source_id = payload.get("version") or payload.get("source_id") or f"manual-{int(utc_now().timestamp())}"
    if not content and payload.get("filePath"):
        # 仅允许读取 uploads/data 目录下文件，防任意路径读
        settings = get_settings()
        allowed_roots = [Path(settings.uploads_dir).resolve(), settings.resolved_data_dir.resolve()]
        try:
            target = Path(str(payload.get("filePath"))).resolve()
            if any(str(target).startswith(str(root)) for root in allowed_roots) and target.is_file():
                content = target.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            content = ""
    if not content:
        content = f"{title} 本地同步占位内容。"
    row = VectorDocument(
        tenant_id=principal.tenant_id or "default",
        source_type="law",
        source_id=source_id,
        title=title,
        content=content[:20000],
        content_hash=str(abs(hash(content))),
        clause_id=payload.get("clause_id"),
        source_name=payload.get("source_name") or title,
        category=payload.get("category") or title,
        law_status=payload.get("status") or "现行",
    )
    db.add(row)
    db.commit()
    return {"synced": 1, "item": serialize_knowledge_doc(row)}
