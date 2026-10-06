from __future__ import annotations

import json
import shutil
import uuid
from datetime import datetime

from app.utils.dt import utc_now
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import Principal, dumps_json, parse_json, require_principal, require_user_id
from app.config import get_settings
from app.db.models import AnalysisJob, Contract, ContractVersion, FocusedReview, User
from app.db.session import get_db
from app.services.access import (
    can_access_contract,
    download_onlyoffice_callback_file,
    is_callback_url_allowed,
    sign_document_access,
    verify_document_access,
    verify_onlyoffice_token,
)
from app.services.upload_validation import stream_upload_to_path, validate_uploaded_file
from app.services.analysis.job import (
    ANALYSIS_STEPS,
    TOTAL_EST_SECONDS,
    cancel_analysis_job,
    create_analysis_job,
    emit_analysis_progress,
    get_active_job_row,
    load_job,
    start_analysis_in_background,
)
from app.services.contract_state_machine import validate_contract_action
from app.services.document.docx_edit import DocxEditError, append_clause_to_docx, replace_text_in_docx
from app.services.document.versioning import create_contract_version_snapshot, diff_text
from app.services.file_extraction import ExtractError, extract_text_from_file, wrap_contract_content
from app.services.llm.chat import call_json_llm
from app.services.rag.knowledge import ensure_seed_knowledge

router = APIRouter(prefix="/contracts", tags=["contracts"])


def _owned_contract(db: Session, contract_id: int, user_id: int, *, tenant_id: str | None = None, role: str | None = None) -> Contract | None:
    contract = db.get(Contract, contract_id)
    if not contract:
        return None
    principal = Principal(user_id=user_id, tenant_id=tenant_id or contract.tenant_id or "default", role=role or "reviewer")
    if not can_access_contract(contract, principal):
        return None
    return contract


def _onlyoffice_config(contract: Contract, ext: str) -> dict:
    settings = get_settings()
    token = sign_document_access(contract.document_key or "", ttl_seconds=7200)
    return {
        "documentType": "word" if ext in {"docx", "doc"} else "pdf",
        "document": {
            "fileType": ext,
            "key": contract.document_key,
            "title": contract.original_filename,
            "url": f"{settings.app_host}/api/contracts/file/{contract.document_key}?token={token}",
        },
        "editorConfig": {
            "mode": "edit",
            "callbackUrl": f"{settings.app_host}/api/contracts/onlyoffice/callback",
        },
    }


@router.post("/upload")
async def upload_contract(
    request: Request,
    file: UploadFile = File(...),
    userId: str | None = Form(None),
    groupId: str | None = Form(None),
    sensitivityLevel: str = Form("internal"),
    principal: Principal = Depends(require_principal),
    db: Session = Depends(get_db),
):
    # 归属一律来自鉴权主体，忽略/校验表单 userId，防止伪造
    if userId and str(userId).isdigit() and int(userId) != int(principal.user_id or 0):
        raise HTTPException(status_code=403, detail="上传用户与登录身份不一致。")
    user_id = int(principal.user_id)
    ext = Path(file.filename or "").suffix.lower()
    if ext not in {".docx", ".pdf", ".txt"}:
        raise HTTPException(status_code=400, detail=f"UNSUPPORTED_FILE_TYPE:{ext}")

    settings = get_settings()
    upload_dir = Path(settings.uploads_dir)
    upload_dir.mkdir(parents=True, exist_ok=True)
    safe_name = f"{int(utc_now().timestamp() * 1000)}-{uuid.uuid4().hex}{ext}"
    dest = upload_dir / safe_name
    try:
        file_size = stream_upload_to_path(file, dest)
        validate_uploaded_file(dest, ext, file.content_type)
    except HTTPException:
        raise
    except Exception:
        if dest.exists():
            dest.unlink(missing_ok=True)
        raise

    document_key = str(uuid.uuid4())
    contract = Contract(
        user_id=user_id,
        tenant_id=principal.tenant_id or "default",
        department_id=principal.department_id,
        owner_department_id=principal.department_id,
        original_filename=file.filename or safe_name,
        storage_path=str(dest),
        storage_provider="local",
        content_type=file.content_type or "application/octet-stream",
        file_size=file_size,
        document_key=document_key,
        group_id=int(groupId) if groupId and groupId.isdigit() else None,
        sensitivity_level=sensitivityLevel or "internal",
        lifecycle_status="draft",
        approval_status="not_submitted",
        risk_status="not_reviewed",
        status="Uploaded",
    )
    extracted_text = None
    try:
        extracted_text = extract_text_from_file(str(dest))
    except ExtractError:
        extracted_text = None

    db.add(contract)
    db.commit()
    db.refresh(contract)

    db.add(
        ContractVersion(
            contract_id=contract.id,
            version_no=1,
            source_action="upload",
            storage_path=str(dest),
            content_text=extracted_text,
            created_by=user_id,
        )
    )
    db.commit()

    return {
        "message": "文件已上传，编辑器配置已生成。",
        "contractId": contract.id,
        "editorConfig": _onlyoffice_config(contract, ext.lstrip(".")),
    }


@router.get("/file/{document_key}")
def get_contract_file(
    document_key: str,
    request: Request,
    token: str | None = None,
    db: Session = Depends(get_db),
):
    contract = db.execute(select(Contract).where(Contract.document_key == document_key)).scalar_one_or_none()
    if not contract or not Path(contract.storage_path).exists():
        raise HTTPException(status_code=404, detail="文件不存在。")
    # OnlyOffice 拉文件：签名 token；用户下载：JWT/principal
    signed_ok = verify_document_access(document_key, token)
    if not signed_ok:
        from app.api.deps import get_principal

        principal = get_principal(
            request=request,
            db=db,
            x_user_id=request.headers.get("X-User-ID"),
            x_tenant_id=request.headers.get("X-Tenant-ID"),
            authorization=request.headers.get("Authorization"),
        )
        if not principal.user_id:
            raise HTTPException(status_code=401, detail="需要登录或有效的文件访问令牌。")
        if not can_access_contract(contract, principal):
            raise HTTPException(status_code=403, detail="无权访问该文件。")
    return FileResponse(contract.storage_path, filename=contract.original_filename, media_type=contract.content_type or "application/octet-stream")


@router.post("/save-callback")
@router.post("/onlyoffice/callback")
def onlyoffice_callback(
    request: Request,
    payload: dict | None = None,
    db: Session = Depends(get_db),
):
    body = payload or {}
    auth = request.headers.get("Authorization")
    if not verify_onlyoffice_token(auth, body):
        print("[OnlyOffice] callback rejected: invalid or missing JWT")
        return {"error": 1}
    try:
        status = body.get("status")
        key = body.get("key")
        url = body.get("url")
        if status in {2, 6} and key and url:
            if not is_callback_url_allowed(str(url)):
                print(f"[OnlyOffice] callback URL blocked: {url}")
                return {"error": 1}
            contract = db.execute(select(Contract).where(Contract.document_key == key)).scalar_one_or_none()
            if contract:
                body = download_onlyoffice_callback_file(str(url))
                Path(contract.storage_path).parent.mkdir(parents=True, exist_ok=True)
                Path(contract.storage_path).write_bytes(body)
                contract.updated_at = utc_now()
                db.commit()
                try:
                    create_contract_version_snapshot(db, contract, "onlyoffice-save", user_id=contract.user_id)
                except Exception as exc:
                    print(f"[OnlyOffice] version snapshot skipped: {exc}")
    except Exception as exc:
        print(f"[OnlyOffice] callback failed: {exc}")
        return {"error": 1}
    return {"error": 0}


@router.post("/pre-analyze")
def pre_analyze(payload: dict, request: Request, db: Session = Depends(get_db)):
    contract_id = payload.get("contractId")
    if not contract_id:
        raise HTTPException(status_code=400, detail="Contract ID is required.")
    user_id = require_user_id(request)
    contract = _owned_contract(db, int(contract_id), user_id)
    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found.")

    try:
        plain_text = extract_text_from_file(contract.storage_path)
    except ExtractError as exc:
        status = 422 if exc.code in {"SCANNED_PDF", "EMPTY_TEXT"} else 500
        raise HTTPException(status_code=status, detail={"error": str(exc), "code": exc.code})

    emit_analysis_progress(db, int(contract_id), {"step": "pre_analysis", "status": "running", "message": "正在进行合同预分析。"})
    prompt = f"""你是专业法务助手。阅读合同后只输出 JSON：
{{
  "contract_type": "合同类型",
  "potential_parties": ["可选审查立场"],
  "suggested_review_points": ["关键审查点"],
  "suggested_core_purposes": ["核心审查目的"]
}}
合同原文：
---
{wrap_contract_content(plain_text)}
---"""
    analysis_result = call_json_llm(prompt)
    analysis_result["template_id"] = "procurement" if "采购" in str(analysis_result.get("contract_type", "")) else "general"
    analysis_result["template_name"] = "采购合同审查模板" if analysis_result["template_id"] == "procurement" else "通用合同审查模板"
    analysis_result["suggested_template_id"] = analysis_result["template_id"]
    analysis_result["text_stats"] = {
        "charCount": len(plain_text),
        "preview": " ".join(plain_text.split())[:200],
    }
    contract.status = "PreAnalyzed"
    contract.analysis_status = "pre_analyzed"
    contract.pre_analysis_data = dumps_json(analysis_result)
    db.commit()
    emit_analysis_progress(
        db,
        int(contract_id),
        {"step": "pre_analysis", "status": "completed", "message": "合同预分析已完成。", "partialResult": {"preAnalysisData": analysis_result}},
    )
    return analysis_result


@router.post("/analyze", status_code=202)
def analyze(payload: dict, request: Request, db: Session = Depends(get_db)):
    contract_id = payload.get("contractId")
    user_perspective = payload.get("userPerspective")
    pre_analysis_data = payload.get("preAnalysisData") or {}
    if not contract_id or not user_perspective or not pre_analysis_data.get("contract_type"):
        raise HTTPException(status_code=400, detail="Incomplete analysis request. A full preAnalysisData object is required.")
    user_id = require_user_id(request)
    contract = _owned_contract(db, int(contract_id), user_id)
    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found.")

    active = get_active_job_row(db, int(contract_id))
    if active:
        raise HTTPException(
            status_code=409,
            detail={"error": "该合同正在分析中，请等待当前分析完成。", "code": "ANALYSIS_IN_PROGRESS", "jobId": active.job_id},
        )

    ensure_seed_knowledge(db)
    try:
        job = create_analysis_job(db, int(contract_id), user_id)
    except ValueError as exc:
        msg = str(exc)
        job_id = msg.split(":", 1)[1] if msg.startswith("ACTIVE:") else None
        raise HTTPException(
            status_code=409,
            detail={"error": "该合同正在分析中，请等待当前分析完成。", "code": "ANALYSIS_IN_PROGRESS", "jobId": job_id},
        )
    contract.analysis_status = "analyzing"
    db.commit()
    start_analysis_in_background(int(contract_id), user_id, user_perspective, pre_analysis_data)
    return {
        "jobId": job["jobId"],
        "contractId": int(contract_id),
        "message": "分析任务已启动，请通过实时进度追踪查看状态。",
        "steps": [{"key": s["key"], "label": s["label"], "weight": s["weight"]} for s in ANALYSIS_STEPS],
        "estimatedTotalSeconds": TOTAL_EST_SECONDS,
    }


@router.get("/analyze-status/{contract_id}")
def analyze_status(contract_id: int, request: Request, db: Session = Depends(get_db)):
    user_id = require_user_id(request)
    contract = _owned_contract(db, contract_id, user_id)
    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found.")
    job = load_job(db, contract_id)
    if job:
        return {
            "contractId": contract_id,
            "jobId": job.get("jobId"),
            "status": job.get("status"),
            "percent": job.get("percent", 0),
            "currentStep": job.get("currentStep"),
            "steps": job.get("steps"),
            "error": job.get("error"),
            "attempts": job.get("attempts", 0),
            "result": job.get("result") or parse_json(contract.analysis_result),
        }
    has_result = bool(contract.analysis_result)
    return {
        "contractId": contract_id,
        "jobId": None,
        "status": "completed" if has_result else (contract.analysis_status or "idle"),
        "percent": 100 if has_result else 0,
        "currentStep": None,
        "steps": ANALYSIS_STEPS,
        "error": None,
        "attempts": 0,
        "result": parse_json(contract.analysis_result),
    }


@router.post("/analyze/{contract_id}/cancel")
def cancel_analyze(contract_id: int, request: Request, db: Session = Depends(get_db)):
    user_id = require_user_id(request)
    contract = _owned_contract(db, contract_id, user_id)
    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found.")
    job = cancel_analysis_job(db, contract_id)
    if not job:
        raise HTTPException(status_code=404, detail={"error": "没有可取消的分析任务", "code": "NO_ACTIVE_JOB"})
    contract.analysis_status = "cancelled"
    db.commit()
    return {"cancelled": True, "jobId": job.get("jobId"), "status": job.get("status")}


@router.post("/analyze/{contract_id}/retry")
def retry_analyze(contract_id: int, payload: dict, request: Request, db: Session = Depends(get_db)):
    user_id = require_user_id(request)
    contract = _owned_contract(db, contract_id, user_id)
    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found.")
    active = get_active_job_row(db, contract_id)
    if active:
        raise HTTPException(status_code=409, detail={"error": "任务仍在执行中", "code": "ANALYSIS_IN_PROGRESS", "jobId": active.job_id})
    user_perspective = payload.get("userPerspective") or contract.perspective or "甲方"
    pre_analysis_data = payload.get("preAnalysisData") or parse_json(contract.pre_analysis_data, {})
    if not pre_analysis_data.get("contract_type"):
        pre_analysis_data["contract_type"] = "通用合同"
    job = create_analysis_job(db, contract_id, user_id, force=True)
    contract.analysis_status = "analyzing"
    db.commit()
    start_analysis_in_background(contract_id, user_id, user_perspective, pre_analysis_data)
    return {"jobId": job["jobId"], "contractId": contract_id, "status": "queued", "attempts": job.get("attempts", 0)}


@router.post("/groups")
def create_group(payload: dict, request: Request, db: Session = Depends(get_db)):
    user_id = require_user_id(request)
    contract_ids = payload.get("contractIds") or payload.get("contract_ids") or []
    if not isinstance(contract_ids, list) or not contract_ids:
        raise HTTPException(status_code=400, detail="contractIds 必填")
    ids = [int(x) for x in contract_ids if str(x).isdigit() or isinstance(x, int)]
    if not ids:
        raise HTTPException(status_code=400, detail="contractIds 无效")
    rows = db.execute(select(Contract).where(Contract.id.in_(ids))).scalars().all()
    owned = [c for c in rows if _owned_contract(db, c.id, user_id)]
    if len(owned) != len(ids):
        raise HTTPException(status_code=404, detail="部分合同不存在或无权访问")
    next_gid = int(db.execute(select(func.max(Contract.group_id))).scalar() or 0) + 1
    name = (payload.get("name") or payload.get("title") or f"合同组-{next_gid}")[:128]
    for c in owned:
        c.group_id = next_gid
    db.commit()
    return {"groupId": next_gid, "name": name, "contractIds": ids, "message": "合同组已创建"}


@router.post("/groups/{group_id}/analyze")
def analyze_group(group_id: int, payload: dict | None = None, request: Request = None, db: Session = Depends(get_db)):
    user_id = require_user_id(request)
    rows = (
        db.execute(select(Contract).where(Contract.group_id == group_id, Contract.user_id == user_id))
        .scalars()
        .all()
    )
    if not rows:
        raise HTTPException(status_code=404, detail="合同组不存在或为空")
    perspective = (payload or {}).get("userPerspective") or (payload or {}).get("user_perspective") or "甲方"
    jobs = []
    for c in rows:
        try:
            job = create_analysis_job(db, c.id, user_id)
        except ValueError as exc:
            msg = str(exc)
            job_id = msg.split(":", 1)[1] if msg.startswith("ACTIVE:") else None
            jobs.append({"contractId": c.id, "jobId": job_id, "status": "already_running"})
            continue
        pre = parse_json(c.pre_analysis_data, {}) or {}
        if not pre.get("contract_type"):
            pre["contract_type"] = "通用合同"
        c.analysis_status = "analyzing"
        c.perspective = perspective
        db.commit()
        start_analysis_in_background(c.id, user_id, perspective, pre)
        jobs.append({"contractId": c.id, "jobId": job["jobId"], "status": "queued"})
    return {"groupId": group_id, "status": "queued", "jobs": jobs}


@router.get("/groups/{group_id}")
def get_group(group_id: int, request: Request, db: Session = Depends(get_db)):
    user_id = require_user_id(request)
    rows = (
        db.execute(
            select(Contract)
            .where(Contract.group_id == group_id)
            .where(Contract.user_id == user_id)
            .order_by(Contract.id.asc())
        )
        .scalars()
        .all()
    )
    if not rows:
        raise HTTPException(status_code=404, detail="合同组不存在")
    contracts = [
        {
            "id": c.id,
            "originalFilename": c.original_filename,
            "status": c.status,
            "riskStatus": c.risk_status,
            "approvalStatus": c.approval_status,
            "updatedAt": c.updated_at.isoformat() if c.updated_at else None,
        }
        for c in rows
    ]
    return {"id": group_id, "contracts": contracts, "count": len(contracts)}


@router.get("/groups/{group_id}/export")
def export_group(group_id: int, request: Request, db: Session = Depends(get_db)):
    user_id = require_user_id(request)
    rows = (
        db.execute(select(Contract).where(Contract.group_id == group_id, Contract.user_id == user_id))
        .scalars()
        .all()
    )
    if not rows:
        raise HTTPException(status_code=404, detail="合同组不存在")
    export_items = []
    for c in rows:
        pre = parse_json(c.pre_analysis_data, {}) or {}
        export_items.append(
            {
                "contractId": c.id,
                "filename": c.original_filename,
                "status": c.status,
                "riskStatus": c.risk_status,
                "contractType": pre.get("contract_type") or pre.get("contractType"),
                "summary": (c.analysis_result or "")[:500] if isinstance(c.analysis_result, str) else None,
            }
        )
    return {"groupId": group_id, "export": "ok", "items": export_items}


@router.delete("/groups/{group_id}")
def delete_group(group_id: int, request: Request, db: Session = Depends(get_db)):
    user_id = require_user_id(request)
    rows = (
        db.execute(select(Contract).where(Contract.group_id == group_id, Contract.user_id == user_id))
        .scalars()
        .all()
    )
    if not rows:
        raise HTTPException(status_code=404, detail="合同组不存在")
    for c in rows:
        c.group_id = None
    db.commit()
    return {"deleted": True, "ungrouped": len(rows)}


@router.get("/history")
@router.get("")
def list_contracts(request: Request, db: Session = Depends(get_db)):
    """对齐 业务模型 crudRoutes：直接返回历史记录数组。"""
    user_id = require_user_id(request)
    rows = (
        db.execute(
            select(Contract)
            .where(Contract.user_id == user_id)
            .where(Contract.group_id.is_(None))
            .order_by(Contract.created_at.desc())
        )
        .scalars()
        .all()
    )
    records = []
    for c in rows:
        pre = parse_json(c.pre_analysis_data, {}) or {}
        result = parse_json(c.analysis_result, {}) or {}
        records.append(
            {
                "id": c.id,
                "original_filename": c.original_filename,
                "created_at": c.created_at.isoformat() if c.created_at else None,
                "status": c.status,
                "lifecycle_status": c.lifecycle_status,
                "approval_status": c.approval_status,
                "risk_status": c.risk_status,
                "sensitivity_level": c.sensitivity_level,
                "record_type": "contract",
                "contract_type": pre.get("contract_type") or "",
                "perspective": c.perspective or "",
                "risk_count": len(result.get("dispute_points") or []),
            }
        )
    return records


@router.get("/ledger")
def ledger(request: Request, db: Session = Depends(get_db), format: str | None = None):
    user_id = require_user_id(request)
    rows = db.execute(select(Contract).where(Contract.user_id == user_id).order_by(Contract.updated_at.desc())).scalars().all()
    items = [
        {
            "id": c.id,
            "filename": c.original_filename,
            "lifecycle_status": c.lifecycle_status,
            "approval_status": c.approval_status,
            "risk_status": c.risk_status,
            "updated_at": c.updated_at.isoformat() if c.updated_at else None,
        }
        for c in rows
    ]
    if format == "csv":
        from fastapi.responses import PlainTextResponse

        lines = ["id,filename,lifecycle_status,approval_status,risk_status"]
        for i in items:
            lines.append(f'{i["id"]},"{i["filename"]}",{i["lifecycle_status"]},{i["approval_status"]},{i["risk_status"]}')
        return PlainTextResponse("\n".join(lines), media_type="text/csv")
    return {"items": items}


@router.get("/{contract_id}")
def get_contract(contract_id: int, request: Request, db: Session = Depends(get_db)):
    user_id = require_user_id(request)
    contract = _owned_contract(db, contract_id, user_id)
    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found.")
    return {
        "id": contract.id,
        "original_filename": contract.original_filename,
        "status": contract.status,
        "analysis_status": contract.analysis_status,
        "lifecycle_status": contract.lifecycle_status,
        "approval_status": contract.approval_status,
        "risk_status": contract.risk_status,
        "perspective": contract.perspective,
        "pre_analysis_data": parse_json(contract.pre_analysis_data),
        "analysis_result": parse_json(contract.analysis_result),
        "document_key": contract.document_key,
        "created_at": contract.created_at.isoformat() if contract.created_at else None,
    }


@router.delete("/{contract_id}")
def delete_contract(contract_id: int, request: Request, db: Session = Depends(get_db)):
    user_id = require_user_id(request)
    contract = _owned_contract(db, contract_id, user_id)
    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found.")
    db.delete(contract)
    db.commit()
    return {"deleted": True}


@router.post("/{contract_id}/lifecycle")
def lifecycle(contract_id: int, payload: dict, request: Request, db: Session = Depends(get_db)):
    user_id = require_user_id(request)
    contract = _owned_contract(db, contract_id, user_id)
    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found.")
    action = payload.get("action")
    result = validate_contract_action(contract, action)
    if not result.get("ok"):
        raise HTTPException(status_code=result.get("status", 400), detail=result.get("error"))
    contract.lifecycle_status = result["target"]
    if action == "mark_signed":
        contract.signed_at = utc_now()
    if action == "mark_reviewed":
        contract.status = "Reviewed"
    db.commit()
    return {"lifecycle_status": contract.lifecycle_status}


@router.get("/{contract_id}/editor-config")
def editor_config(contract_id: int, request: Request, db: Session = Depends(get_db)):
    user_id = require_user_id(request)
    contract = _owned_contract(db, contract_id, user_id)
    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found.")
    ext = Path(contract.storage_path).suffix.lstrip(".")
    return {"editorConfig": _onlyoffice_config(contract, ext)}


@router.get("/{contract_id}/versions")
def versions(contract_id: int, request: Request, db: Session = Depends(get_db)):
    user_id = require_user_id(request)
    if not _owned_contract(db, contract_id, user_id):
        raise HTTPException(status_code=404, detail="Contract not found.")
    rows = (
        db.execute(select(ContractVersion).where(ContractVersion.contract_id == contract_id).order_by(ContractVersion.version_no.desc()))
        .scalars()
        .all()
    )
    versions_list = [
        {
            "id": r.id,
            "version_no": r.version_no,
            "source_action": getattr(r, "source_action", None),
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]
    return {"versions": versions_list, "items": versions_list}


@router.get("/{contract_id}/diff")
def diff(
    contract_id: int,
    request: Request,
    db: Session = Depends(get_db),
    fromVersionId: int | None = None,
    toVersionId: int | None = None,
    versionId: int | None = None,
):
    user_id = require_user_id(request)
    contract = _owned_contract(db, contract_id, user_id)
    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found.")

    if fromVersionId and toVersionId:
        from_ver = db.get(ContractVersion, fromVersionId)
        to_ver = db.get(ContractVersion, toVersionId)
        if not from_ver or not to_ver or from_ver.contract_id != contract_id or to_ver.contract_id != contract_id:
            raise HTTPException(status_code=404, detail={"error": "未找到指定的版本快照。", "code": "VERSION_NOT_FOUND"})
        return {
            "fromVersion": {
                "id": from_ver.id,
                "version_no": from_ver.version_no,
                "source_action": getattr(from_ver, "source_action", None),
                "created_at": from_ver.created_at.isoformat() if from_ver.created_at else None,
            },
            "toVersion": {
                "id": to_ver.id,
                "version_no": to_ver.version_no,
                "source_action": getattr(to_ver, "source_action", None),
                "created_at": to_ver.created_at.isoformat() if to_ver.created_at else None,
            },
            "diff": diff_text(from_ver.content_text or "", to_ver.content_text or ""),
        }

    query = select(ContractVersion).where(ContractVersion.contract_id == contract_id)
    if versionId:
        query = query.where(ContractVersion.id == versionId)
    version = db.execute(query.order_by(ContractVersion.version_no.desc())).scalars().first()
    if not version:
        raise HTTPException(status_code=404, detail={"error": "暂无可对比的版本快照。", "code": "NO_VERSION"})
    try:
        current_text = extract_text_from_file(contract.storage_path)
    except ExtractError:
        current_text = ""
    return {
        "version": {
            "id": version.id,
            "version_no": version.version_no,
            "source_action": getattr(version, "source_action", None),
            "created_at": version.created_at.isoformat() if version.created_at else None,
        },
        "diff": diff_text(version.content_text or "", current_text),
    }


@router.get("/{contract_id}/export-report")
def export_report(contract_id: int, request: Request, db: Session = Depends(get_db), format: str = "pdf"):
    user_id = require_user_id(request)
    contract = _owned_contract(db, contract_id, user_id)
    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found.")
    result = parse_json(contract.analysis_result, {})
    if (format or "pdf").lower() == "html":
        from fastapi.responses import HTMLResponse

        html = f"<html><body><h1>合同审查报告</h1><pre>{json.dumps(result, ensure_ascii=False, indent=2)}</pre></body></html>"
        return HTMLResponse(html)
    from fastapi.responses import Response

    from app.services.document.pdf_report import build_review_report_pdf

    pdf_bytes = build_review_report_pdf(
        contract_name=contract.original_filename or f"contract-{contract_id}",
        analysis=result if isinstance(result, dict) else {},
        contract_id=contract_id,
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="contract-{contract_id}-report.pdf"'},
    )


@router.get("/{contract_id}/focused-reviews")
def focused_reviews(contract_id: int, request: Request, db: Session = Depends(get_db)):
    user_id = require_user_id(request)
    if not _owned_contract(db, contract_id, user_id):
        raise HTTPException(status_code=404, detail="Contract not found.")
    rows = db.execute(select(FocusedReview).where(FocusedReview.contract_id == contract_id)).scalars().all()
    return {"items": [{"id": r.id, "selected_text": r.selected_text, "result": parse_json(r.result_json)} for r in rows]}


@router.post("/review-text")
def review_text(payload: dict, request: Request, db: Session = Depends(get_db)):
    user_id = require_user_id(request)
    contract_id = int(payload.get("contractId"))
    selected = payload.get("selectedText") or payload.get("text") or ""
    contract = _owned_contract(db, contract_id, user_id)
    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found.")
    result = call_json_llm(
        f"请专项审查以下条款并输出含 dispute_points 的 JSON。条款：{selected}"
    )
    row = FocusedReview(
        contract_id=contract_id,
        tenant_id=contract.tenant_id,
        selected_text=selected,
        result_json=dumps_json(result),
        created_by=user_id,
    )
    db.add(row)
    db.commit()
    return {"reviewId": row.id, "result": result}


@router.delete("/focused-reviews/{review_id}")
def delete_focused(review_id: int, request: Request, db: Session = Depends(get_db)):
    require_user_id(request)
    row = db.get(FocusedReview, review_id)
    if not row:
        raise HTTPException(status_code=404, detail="not found")
    db.delete(row)
    db.commit()
    return {"deleted": True}


@router.post("/{contract_id}/force-save")
def force_save(contract_id: int, payload: dict | None = None, request: Request = None, db: Session = Depends(get_db)):
    user_id = require_user_id(request)
    contract = _owned_contract(db, contract_id, user_id)
    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found.")
    version = create_contract_version_snapshot(db, contract, "force-save", user_id=user_id)
    next_key = str(uuid.uuid4())
    contract.document_key = next_key
    contract.updated_at = utc_now()
    db.commit()
    ext = Path(contract.storage_path).suffix.lstrip(".") or "docx"
    return {"saved": True, "version": version, "editorConfig": _onlyoffice_config(contract, ext)}


@router.post("/{contract_id}/review-incremental")
def review_incremental(contract_id: int, payload: dict | None = None, request: Request = None, db: Session = Depends(get_db)):
    user_id = require_user_id(request)
    contract = _owned_contract(db, contract_id, user_id)
    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found.")
    versions = (
        db.execute(
            select(ContractVersion)
            .where(ContractVersion.contract_id == contract_id)
            .order_by(ContractVersion.version_no.desc())
            .limit(2)
        )
        .scalars()
        .all()
    )
    try:
        current_text = extract_text_from_file(contract.storage_path) if contract.storage_path else ""
    except ExtractError:
        current_text = ""
    baseline = ""
    baseline_version = None
    if versions:
        # 与最近快照对比；若当前文本与最新快照相同则再与上一版对比
        latest = versions[0]
        baseline = latest.content_text or ""
        baseline_version = latest.version_no
        if baseline.strip() == (current_text or "").strip() and len(versions) > 1:
            prev = versions[1]
            baseline = prev.content_text or ""
            baseline_version = prev.version_no
    elif (payload or {}).get("baselineText"):
        baseline = str((payload or {}).get("baselineText") or "")
        baseline_version = "payload"
    diff = diff_text(baseline, current_text or "")
    meaningful = [d for d in diff if d.get("type") in {"insert", "delete"}]
    highlights = []
    for item in meaningful[:40]:
        text = (item.get("text") or "").strip()
        if len(text) < 2:
            continue
        highlights.append(
            {
                "type": item["type"],
                "text": text[:240],
                "riskHint": "新增内容需关注权利义务是否均衡" if item["type"] == "insert" else "删除内容可能削弱既有约束",
            }
        )
    # 有实质变更时创建增量快照，便于下次对比
    snapshot = None
    if meaningful:
        snapshot = create_contract_version_snapshot(db, contract, "incremental-review", user_id=user_id)
    return {
        "contractId": contract_id,
        "baselineVersion": baseline_version,
        "changeCount": len(meaningful),
        "changes": meaningful[:80],
        "highlights": highlights,
        "snapshot": snapshot,
        "message": "增量审查完成（无变更）。" if not meaningful else f"增量审查完成，发现 {len(meaningful)} 处变更。",
    }


@router.post("/{contract_id}/simulate-negotiation")
def simulate_negotiation(contract_id: int, payload: dict, request: Request, db: Session = Depends(get_db)):
    user_id = require_user_id(request)
    if not _owned_contract(db, contract_id, user_id):
        raise HTTPException(status_code=404, detail="Contract not found.")
    suggestion = payload.get("suggestion") or ""
    return {
        "counter_arguments": ["对方可能主张商业惯例已覆盖该风险"],
        "compromise": "可折中为明确验收标准但不提高违约金上限",
        "talking_points": [f"围绕建议「{suggestion[:40]}」强调履约确定性"],
    }


def _require_docx(contract: Contract) -> str:
    ext = Path(contract.storage_path).suffix.lower().lstrip(".")
    if ext != "docx":
        raise HTTPException(
            status_code=400,
            detail={"error": "PDF 文件暂不支持原文直接改写，请使用 PDF 批注意见或审查报告导出。", "code": "PDF_REPLACE_NOT_SUPPORTED"},
        )
    return ext


@router.post("/{contract_id}/replace-text")
def replace_text(contract_id: int, payload: dict, request: Request, db: Session = Depends(get_db)):
    user_id = require_user_id(request)
    contract = _owned_contract(db, contract_id, user_id)
    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found.")
    original_text = payload.get("originalText") or payload.get("oldText") or payload.get("old")
    suggested_text = payload.get("suggestedText") or payload.get("newText") or payload.get("new")
    if not original_text or suggested_text is None:
        raise HTTPException(status_code=400, detail={"error": "originalText and suggestedText are required.", "code": "REPLACE_REQUIRED"})
    ext = _require_docx(contract)
    version = create_contract_version_snapshot(db, contract, "replace-text", user_id=user_id)
    try:
        replacements = replace_text_in_docx(
            contract.storage_path,
            str(original_text),
            str(suggested_text),
            payload.get("originalCandidates") or payload.get("original_candidates") or [],
        )
    except DocxEditError as exc:
        if exc.code == "DOCX_EXACT_TEXT_NOT_FOUND":
            raise HTTPException(
                status_code=409,
                detail={"error": "未能在 DOCX 源文件中精确匹配原文，请先定位原文或缩短替换片段后重试。", "code": exc.code},
            )
        raise HTTPException(status_code=500, detail={"error": "服务端 DOCX 替换失败。", "code": exc.code})
    next_key = str(uuid.uuid4())
    contract.document_key = next_key
    contract.updated_at = utc_now()
    db.commit()
    return {
        "replacements": replacements,
        "version": version,
        "editorConfig": _onlyoffice_config(contract, ext),
    }


@router.post("/{contract_id}/batch-replace-text")
def batch_replace_text(contract_id: int, payload: dict, request: Request, db: Session = Depends(get_db)):
    user_id = require_user_id(request)
    contract = _owned_contract(db, contract_id, user_id)
    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found.")
    suggestions = payload.get("suggestions") if isinstance(payload.get("suggestions"), list) else payload.get("replacements") or []
    if not suggestions:
        raise HTTPException(status_code=400, detail={"error": "请至少选择一条修改建议。", "code": "EMPTY_SUGGESTIONS"})
    ext = _require_docx(contract)
    version = create_contract_version_snapshot(db, contract, "batch-replace-text", user_id=user_id)
    results = []
    total = 0
    succeeded = 0
    failed = 0
    for index, item in enumerate(suggestions):
        original_text = item.get("originalText") or item.get("original_text") or item.get("original_clause") or item.get("oldText")
        suggested_text = item.get("suggestedText") or item.get("suggested_text") or item.get("modification") or item.get("newText")
        if not original_text or suggested_text is None:
            failed += 1
            results.append({"index": index, "ok": False, "error": "缺少原文或建议修改文本。", "title": item.get("title") or ""})
            continue
        try:
            count = replace_text_in_docx(
                contract.storage_path,
                str(original_text),
                str(suggested_text),
                item.get("originalCandidates") or item.get("original_candidates") or [],
            )
            total += count
            succeeded += 1
            results.append({"index": index, "ok": True, "replacements": count, "title": item.get("title") or ""})
        except DocxEditError as exc:
            failed += 1
            results.append({"index": index, "ok": False, "error": str(exc), "title": item.get("title") or ""})
    next_key = str(uuid.uuid4())
    contract.document_key = next_key
    contract.updated_at = utc_now()
    db.commit()
    return {
        "version": version,
        "totalReplacements": total,
        "succeededCount": succeeded,
        "failedCount": failed,
        "results": results,
        "editorConfig": _onlyoffice_config(contract, ext),
    }


@router.post("/{contract_id}/append-clause")
def append_clause(contract_id: int, payload: dict, request: Request, db: Session = Depends(get_db)):
    user_id = require_user_id(request)
    contract = _owned_contract(db, contract_id, user_id)
    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found.")
    title = payload.get("title")
    content = payload.get("content") or payload.get("clause") or payload.get("text") or ""
    if not str(content).strip():
        raise HTTPException(status_code=400, detail={"error": "追加条款内容不能为空。", "code": "CLAUSE_REQUIRED"})
    ext = _require_docx(contract)
    version = create_contract_version_snapshot(db, contract, "append-clause", user_id=user_id)
    try:
        append_clause_to_docx(contract.storage_path, title=title, content=str(content))
    except DocxEditError as exc:
        raise HTTPException(status_code=500, detail={"error": "追加条款失败。", "code": exc.code})
    next_key = str(uuid.uuid4())
    contract.document_key = next_key
    contract.updated_at = utc_now()
    db.commit()
    return {
        "ok": True,
        "version": version,
        "message": f"已追加条款「{title or '未命名条款'}」到文档末尾。",
        "editorConfig": _onlyoffice_config(contract, ext),
    }


@router.get("/{contract_id}/pdf-annotations")
def pdf_annotations(contract_id: int, request: Request, db: Session = Depends(get_db)):
    user_id = require_user_id(request)
    contract = _owned_contract(db, contract_id, user_id)
    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found.")
    from fastapi.responses import Response

    from app.services.document.pdf_report import build_annotation_pdf

    result = parse_json(contract.analysis_result, {})
    pdf_bytes = build_annotation_pdf(
        contract_name=contract.original_filename or f"contract-{contract_id}",
        analysis=result if isinstance(result, dict) else {},
        contract_id=contract_id,
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="contract-{contract_id}-annotations.pdf"'},
    )


