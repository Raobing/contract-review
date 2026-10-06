"""业务运营相关路由（对齐 业务模型 business.js + 前端 Business.vue）。"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.deps import Principal, require_principal
from app.db.models import (
    ApprovalTask,
    Contract,
    ContractApplication,
    ContractObligation,
    Counterparty,
    NotificationTask,
)
from app.db.session import get_db
from app.services.access import require_tenant_row
from app.utils.dt import utc_now

router = APIRouter(tags=["business"])


def _can_manage(role: str | None) -> bool:
    return (role or "") in {"admin", "legal_manager"}


def _parse_date(value) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _create_notification(
    db: Session,
    *,
    tenant_id: str,
    user_id: int | None,
    type_: str,
    title: str,
    content: str = "",
    resource_type: str | None = None,
    resource_id: int | None = None,
) -> None:
    if not user_id:
        return
    existing = db.execute(
        select(NotificationTask).where(
            NotificationTask.tenant_id == tenant_id,
            NotificationTask.user_id == user_id,
            NotificationTask.type == type_,
            NotificationTask.resource_type == resource_type,
            NotificationTask.resource_id == resource_id,
            NotificationTask.status == "unread",
        )
    ).scalar_one_or_none()
    if existing:
        return
    db.add(
        NotificationTask(
            tenant_id=tenant_id,
            user_id=user_id,
            type=type_,
            title=title,
            content=content or "",
            resource_type=resource_type,
            resource_id=resource_id,
            status="unread",
        )
    )


def _counterparty_item(r: Counterparty) -> dict:
    return {
        "id": r.id,
        "name": r.name,
        "unified_code": r.unified_code or r.credit_code,
        "legal_representative": r.legal_representative or r.legal_person,
        "company_status": r.company_status,
        "risk_level": r.risk_level or "unknown",
        "blacklisted": bool(r.blacklisted),
        "credit_code": r.credit_code or r.unified_code,
        "legal_person": r.legal_person or r.legal_representative,
        "status": r.status or ("blacklisted" if r.blacklisted else "active"),
    }


def _application_item(r: ContractApplication, counterparty_name: str | None = None) -> dict:
    return {
        "id": r.id,
        "title": r.title,
        "contract_type": r.contract_type,
        "counterparty_id": r.counterparty_id,
        "counterparty_name": counterparty_name,
        "amount": r.amount,
        "currency": r.currency or "CNY",
        "budget_source": r.budget_source,
        "expected_sign_date": str(r.expected_sign_date) if r.expected_sign_date else None,
        "purpose": r.purpose,
        "status": r.status,
        "contract_id": r.contract_id,
        "applicant_user_id": r.applicant_user_id,
        "department_id": r.department_id,
    }


def _obligation_item(r: ContractObligation) -> dict:
    return {
        "id": r.id,
        "contract_id": r.contract_id,
        "type": r.type,
        "title": r.title,
        "description": r.description,
        "amount": r.amount,
        "due_date": str(r.due_date) if r.due_date else None,
        "status": r.status,
        "owner_user_id": r.owner_user_id,
    }


def _notification_item(r: NotificationTask) -> dict:
    return {
        "id": r.id,
        "type": r.type,
        "title": r.title,
        "content": r.content,
        "status": r.status,
        "resource_type": r.resource_type,
        "resource_id": r.resource_id,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


@router.get("/business/counterparties")
def counterparties(principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    rows = (
        db.execute(
            select(Counterparty)
            .where(Counterparty.tenant_id == principal.tenant_id)
            .order_by(Counterparty.updated_at.desc())
            .limit(100)
        )
        .scalars()
        .all()
    )
    return {"items": [_counterparty_item(r) for r in rows]}


@router.post("/business/counterparties")
def create_counterparty(payload: dict, principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    name = (payload.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail={"error": "相对方名称必填。", "code": "BAD_REQUEST"})
    unified = payload.get("unified_code") or payload.get("credit_code")
    legal = payload.get("legal_representative") or payload.get("legal_person")
    row = Counterparty(
        tenant_id=principal.tenant_id,
        name=name,
        unified_code=unified,
        legal_representative=legal,
        company_status=payload.get("company_status"),
        risk_level=payload.get("risk_level") or "unknown",
        blacklisted=bool(payload.get("blacklisted")),
        credit_code=unified,
        legal_person=legal,
        status="blacklisted" if payload.get("blacklisted") else "active",
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return {"id": row.id, "item": _counterparty_item(row)}


@router.patch("/business/counterparties/{cid}")
def patch_counterparty(cid: int, payload: dict, principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    # 先做租户隔离（跨租户 404），再校验管理角色
    row = require_tenant_row(db.get(Counterparty, cid), principal, entity="counterparty")
    if not _can_manage(principal.role):
        raise HTTPException(status_code=403, detail={"error": "无权维护相对方档案。", "code": "FORBIDDEN"})
    mapping = {
        "name": "name",
        "unified_code": "unified_code",
        "legal_representative": "legal_representative",
        "company_status": "company_status",
        "risk_level": "risk_level",
        "credit_code": "credit_code",
        "legal_person": "legal_person",
        "status": "status",
    }
    for src, attr in mapping.items():
        if src in payload:
            setattr(row, attr, payload[src])
    if "unified_code" in payload:
        row.credit_code = payload["unified_code"]
    if "legal_representative" in payload:
        row.legal_person = payload["legal_representative"]
    if "blacklisted" in payload:
        row.blacklisted = bool(payload["blacklisted"])
        if row.blacklisted:
            row.status = "blacklisted"
    db.commit()
    return {"updated": True}


@router.get("/business/applications")
def applications(principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    q = (
        select(ContractApplication, Counterparty.name)
        .outerjoin(Counterparty, Counterparty.id == ContractApplication.counterparty_id)
        .where(ContractApplication.tenant_id == principal.tenant_id)
        .order_by(ContractApplication.created_at.desc())
        .limit(100)
    )
    if not _can_manage(principal.role):
        q = q.where(ContractApplication.applicant_user_id == principal.user_id)
    rows = db.execute(q).all()
    return {"items": [_application_item(app, cp_name) for app, cp_name in rows]}


@router.post("/business/applications")
def create_application(payload: dict, principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    title = (payload.get("title") or "").strip()
    if not title:
        raise HTTPException(status_code=400, detail={"error": "立项标题必填。", "code": "BAD_REQUEST"})
    counterparty_id = payload.get("counterparty_id") or None
    if counterparty_id in ("", 0, "0"):
        counterparty_id = None
    if counterparty_id is not None:
        counterparty_id = int(counterparty_id)
    row = ContractApplication(
        tenant_id=principal.tenant_id,
        applicant_user_id=principal.user_id,
        department_id=payload.get("department_id") or principal.department_id,
        counterparty_id=counterparty_id,
        contract_id=payload.get("contract_id"),
        title=title,
        contract_type=payload.get("contract_type"),
        amount=float(payload["amount"]) if payload.get("amount") not in (None, "") else None,
        currency=payload.get("currency") or "CNY",
        budget_source=payload.get("budget_source"),
        expected_sign_date=_parse_date(payload.get("expected_sign_date")),
        purpose=payload.get("purpose") or "",
        status="submitted",
        metadata_json={},
    )
    db.add(row)
    db.flush()
    _create_notification(
        db,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        type_="contract_application",
        title="合同立项已提交",
        content=f"立项「{title}」已进入合同业务流程。",
        resource_type="contract_application",
        resource_id=row.id,
    )
    db.commit()
    db.refresh(row)
    cp_name = None
    if row.counterparty_id:
        cp = db.get(Counterparty, row.counterparty_id)
        cp_name = cp.name if cp else None
    return {"id": row.id, "item": _application_item(row, cp_name)}


@router.patch("/business/applications/{aid}")
def patch_application(aid: int, payload: dict, principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    row = require_tenant_row(db.get(ContractApplication, aid), principal, entity="application")
    if row.applicant_user_id != principal.user_id and not _can_manage(principal.role):
        raise HTTPException(status_code=403, detail={"error": "无权处理该立项。", "code": "FORBIDDEN"})
    for k in ("status", "contract_id", "counterparty_id", "title", "contract_type", "amount", "budget_source", "purpose"):
        if k in payload:
            setattr(row, k, payload[k])
    if "expected_sign_date" in payload:
        row.expected_sign_date = _parse_date(payload.get("expected_sign_date"))
    db.commit()
    return {"updated": True}


@router.get("/business/contracts/{contract_id}/obligations")
def obligations(contract_id: int, principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    contract = require_tenant_row(db.get(Contract, contract_id), principal, entity="contract")
    rows = (
        db.execute(
            select(ContractObligation)
            .where(
                ContractObligation.tenant_id == principal.tenant_id,
                ContractObligation.contract_id == contract.id,
            )
            .order_by(ContractObligation.due_date.asc().nulls_last())
        )
        .scalars()
        .all()
    )
    return {"items": [_obligation_item(r) for r in rows]}


@router.post("/business/contracts/{contract_id}/obligations")
def create_obligation(contract_id: int, payload: dict, principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    contract = require_tenant_row(db.get(Contract, contract_id), principal, entity="contract")
    title = (payload.get("title") or "").strip()
    if not title:
        raise HTTPException(status_code=400, detail={"error": "履约节点标题必填。", "code": "BAD_REQUEST"})
    owner_id = payload.get("owner_user_id") or principal.user_id
    due = _parse_date(payload.get("due_date"))
    row = ContractObligation(
        tenant_id=principal.tenant_id,
        contract_id=contract.id,
        type=payload.get("type") or "milestone",
        title=title,
        description=payload.get("description") or payload.get("note") or "",
        amount=float(payload["amount"]) if payload.get("amount") not in (None, "") else None,
        due_date=due,
        owner_user_id=owner_id,
        status="pending",
    )
    db.add(row)
    db.flush()
    _create_notification(
        db,
        tenant_id=principal.tenant_id,
        user_id=owner_id,
        type_="contract_obligation",
        title="新增合同履约节点",
        content=f"节点「{title}」{'应于 ' + str(due) + ' 前处理。' if due else '已创建。'}",
        resource_type="contract_obligation",
        resource_id=row.id,
    )
    db.commit()
    db.refresh(row)
    return {"id": row.id, "item": _obligation_item(row)}


@router.patch("/business/obligations/{oid}")
def patch_obligation(oid: int, payload: dict, principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    row = require_tenant_row(db.get(ContractObligation, oid), principal, entity="obligation")
    if "title" in payload:
        row.title = payload["title"]
    if "status" in payload:
        row.status = payload["status"]
        if payload["status"] == "completed":
            row.completed_at = utc_now()
    if "description" in payload or "note" in payload:
        row.description = payload.get("description") or payload.get("note")
    db.commit()
    return {"updated": True}


@router.get("/business/notifications")
def notifications(principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    q = select(NotificationTask).where(
        NotificationTask.tenant_id == principal.tenant_id,
        NotificationTask.user_id == principal.user_id,
    )
    rows = db.execute(q.order_by(NotificationTask.created_at.desc()).limit(100)).scalars().all()
    return {"items": [_notification_item(r) for r in rows]}


@router.patch("/business/notifications/{nid}/read")
def read_notification(nid: int, principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    row = db.get(NotificationTask, nid)
    if not row or row.user_id != principal.user_id or row.tenant_id != principal.tenant_id:
        raise HTTPException(status_code=404, detail={"error": "notification not found.", "code": "NOT_FOUND"})
    row.status = "read"
    row.read_at = utc_now()
    db.commit()
    return {"updated": True}


@router.get("/business/workbench")
def workbench(principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    tid = principal.tenant_id
    uid = principal.user_id
    manage = _can_manage(principal.role)

    unread = db.execute(
        select(func.count())
        .select_from(NotificationTask)
        .where(
            NotificationTask.tenant_id == tid,
            NotificationTask.user_id == uid,
            NotificationTask.status == "unread",
        )
    ).scalar_one()

    appr_q = select(func.count()).select_from(ApprovalTask).where(
        ApprovalTask.tenant_id == tid, ApprovalTask.status == "pending"
    )
    if not manage:
        appr_q = appr_q.where(
            or_(ApprovalTask.assignee_user_id == uid, ApprovalTask.assignee_value == principal.role)
        )
    pending_approvals = db.execute(appr_q).scalar_one()

    app_q = select(func.count()).select_from(ContractApplication).where(
        ContractApplication.tenant_id == tid,
        ContractApplication.status.in_(["submitted", "approved", "in_progress"]),
    )
    if not manage:
        app_q = app_q.where(ContractApplication.applicant_user_id == uid)
    active_applications = db.execute(app_q).scalar_one()

    obl_q = select(func.count()).select_from(ContractObligation).where(
        ContractObligation.tenant_id == tid,
        ContractObligation.status.in_(["pending", "overdue"]),
    )
    if not manage:
        obl_q = obl_q.where(ContractObligation.owner_user_id == uid)
    open_obligations = db.execute(obl_q).scalar_one()

    ren_q = select(func.count()).select_from(ContractObligation).where(
        ContractObligation.tenant_id == tid,
        ContractObligation.type == "renewal",
        ContractObligation.status.in_(["pending", "overdue"]),
    )
    if not manage:
        ren_q = ren_q.where(ContractObligation.owner_user_id == uid)
    renewal_tasks = db.execute(ren_q).scalar_one()

    return {
        "summary": {
            "unread_notifications": int(unread or 0),
            "pending_approvals": int(pending_approvals or 0),
            "active_applications": int(active_applications or 0),
            "open_obligations": int(open_obligations or 0),
            "renewal_tasks": int(renewal_tasks or 0),
        }
    }


@router.post("/business/reminders/scan")
def reminders_scan(principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    tid = principal.tenant_id
    uid = principal.user_id
    manage = _can_manage(principal.role)
    today = date.today()
    sign_window = today + timedelta(days=7)
    renewal_window = today + timedelta(days=30)
    approval_deadline = utc_now() - timedelta(hours=48)
    stats = {"approval_overdue": 0, "sign_due": 0, "obligation_overdue": 0, "renewal_due": 0}

    appr_q = select(ApprovalTask).where(
        ApprovalTask.tenant_id == tid,
        ApprovalTask.status == "pending",
        ApprovalTask.created_at <= approval_deadline,
    )
    if not manage:
        appr_q = appr_q.where(ApprovalTask.assignee_user_id == uid)
    overdue_approvals = db.execute(appr_q).scalars().all()
    for task in overdue_approvals:
        contract = db.get(Contract, task.contract_id) if task.contract_id else None
        _create_notification(
            db,
            tenant_id=tid,
            user_id=task.assignee_user_id or uid,
            type_="approval_sla",
            title="审批任务已超过 SLA",
            content=f"审批任务「{(contract.original_filename if contract else None) or f'#{task.id}'}」已超过 48 小时未处理。",
            resource_type="approval_task",
            resource_id=task.id,
        )
    stats["approval_overdue"] = len(overdue_approvals)

    app_q = select(ContractApplication).where(
        ContractApplication.tenant_id == tid,
        ContractApplication.status.in_(["submitted", "approved", "in_progress"]),
        ContractApplication.expected_sign_date.is_not(None),
        ContractApplication.expected_sign_date <= sign_window,
    )
    if not manage:
        app_q = app_q.where(ContractApplication.applicant_user_id == uid)
    sign_due = db.execute(app_q).scalars().all()
    for item in sign_due:
        _create_notification(
            db,
            tenant_id=tid,
            user_id=item.applicant_user_id or uid,
            type_="sign_due",
            title="合同预计签署日期临近",
            content=f"立项「{item.title}」预计签署日为 {item.expected_sign_date}。",
            resource_type="contract_application",
            resource_id=item.id,
        )
    stats["sign_due"] = len(sign_due)

    obl_q = select(ContractObligation).where(
        ContractObligation.tenant_id == tid,
        ContractObligation.status == "pending",
        ContractObligation.due_date.is_not(None),
        ContractObligation.due_date < today,
    )
    if not manage:
        obl_q = obl_q.where(ContractObligation.owner_user_id == uid)
    overdue_obl = db.execute(obl_q).scalars().all()
    for item in overdue_obl:
        item.status = "overdue"
        _create_notification(
            db,
            tenant_id=tid,
            user_id=item.owner_user_id or uid,
            type_="obligation_overdue",
            title="合同履约节点已逾期",
            content=f"履约节点「{item.title}」已于 {item.due_date} 到期。",
            resource_type="contract_obligation",
            resource_id=item.id,
        )
    stats["obligation_overdue"] = len(overdue_obl)

    ren_q = select(ContractObligation).where(
        ContractObligation.tenant_id == tid,
        ContractObligation.type == "renewal",
        ContractObligation.status.in_(["pending", "overdue"]),
        ContractObligation.due_date.is_not(None),
        ContractObligation.due_date <= renewal_window,
    )
    if not manage:
        ren_q = ren_q.where(ContractObligation.owner_user_id == uid)
    renewal_due = db.execute(ren_q).scalars().all()
    for item in renewal_due:
        _create_notification(
            db,
            tenant_id=tid,
            user_id=item.owner_user_id or uid,
            type_="renewal_due",
            title="合同续约节点临近",
            content=f"续约节点「{item.title}」计划日期为 {item.due_date}。",
            resource_type="contract_obligation",
            resource_id=item.id,
        )
    stats["renewal_due"] = len(renewal_due)

    db.commit()
    return {"scanned": True, "stats": stats}


