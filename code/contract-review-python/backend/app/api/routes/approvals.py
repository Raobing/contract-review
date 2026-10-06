from __future__ import annotations

import json
from datetime import datetime

from app.utils.dt import utc_now

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import Principal, parse_json, require_principal
from app.db.models import ApprovalEvent, ApprovalFlow, ApprovalInstance, ApprovalTask, Contract, NotificationTask
from app.db.session import get_db
from app.services.access import require_contract_access
from app.services.contract_state_machine import validate_contract_action

router = APIRouter(prefix="/approvals", tags=["approvals"])


def _privileged_role(role: str | None) -> bool:
    return (role or "") in {"admin", "legal_manager"}


def _is_task_assignee(task: ApprovalTask, principal: Principal) -> bool:
    if _privileged_role(principal.role):
        return True
    if task.assignee_user_id is not None and int(task.assignee_user_id) == int(principal.user_id or 0):
        return True
    if (task.assignee_type or "role") == "role" and task.assignee_value == principal.role:
        return True
    return False


def _task_visible(task: ApprovalTask, principal: Principal) -> bool:
    if task.tenant_id != principal.tenant_id:
        return False
    return _is_task_assignee(task, principal)


def _load_task_for_actor(db: Session, task_id: int, principal: Principal, *, assignee_only: bool = True) -> ApprovalTask:
    task = db.get(ApprovalTask, task_id)
    if not task or task.tenant_id != principal.tenant_id:
        raise HTTPException(status_code=404, detail="任务不存在")
    require_contract_access(db, int(task.contract_id), principal)
    if assignee_only and not _is_task_assignee(task, principal):
        raise HTTPException(status_code=403, detail="无权处理该审批任务。")
    return task


def _load_instance_for_view(db: Session, instance_id: int, principal: Principal) -> ApprovalInstance:
    instance = db.get(ApprovalInstance, instance_id)
    if not instance or instance.tenant_id != principal.tenant_id:
        raise HTTPException(status_code=404, detail="实例不存在")
    require_contract_access(db, int(instance.contract_id), principal)
    return instance


def _default_steps():
    return [
        {"step_no": 1, "name": "法务复核", "assignee_type": "role", "assignee_value": "legal_manager"},
        {"step_no": 2, "name": "业务负责人确认", "assignee_type": "role", "assignee_value": "reviewer"},
    ]


def resolve_flow_for_contract(db: Session, tenant_id: str, contract: Contract) -> dict:
    flows = db.execute(
        select(ApprovalFlow).where(ApprovalFlow.tenant_id == tenant_id, ApprovalFlow.is_active.is_(True))
    ).scalars().all()
    if flows:
        flow = flows[0]
        return {"id": flow.id, "name": flow.name, "steps": parse_json(flow.steps, _default_steps())}
    return {"id": None, "name": "默认两级审批", "steps": _default_steps()}


@router.get("/flows")
def list_flows(principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    rows = db.execute(select(ApprovalFlow).where(ApprovalFlow.tenant_id == principal.tenant_id)).scalars().all()
    return {
        "items": [
            {
                "id": r.id,
                "name": r.name,
                "contract_type": r.contract_type,
                "risk_level": r.risk_level,
                "is_active": r.is_active,
                "steps": parse_json(r.steps, []),
            }
            for r in rows
        ]
    }


@router.post("/flows", status_code=201)
def create_flow(payload: dict, principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    if principal.role not in {"admin", "legal_manager"}:
        raise HTTPException(status_code=403, detail="仅管理员或法务负责人可配置审批流。")
    name = payload.get("name")
    steps = payload.get("steps")
    if not name or not isinstance(steps, list) or not steps:
        raise HTTPException(status_code=400, detail="name 与 steps 必填。")
    normalized = [
        {
            "step_no": int(s.get("step_no") or i + 1),
            "name": s.get("name") or f"审批节点 {i + 1}",
            "assignee_type": s.get("assignee_type") or "role",
            "assignee_value": s.get("assignee_value") or "legal_manager",
            "assignee_user_id": s.get("assignee_user_id"),
        }
        for i, s in enumerate(steps)
    ]
    row = ApprovalFlow(
        tenant_id=principal.tenant_id,
        name=name,
        contract_type=payload.get("contract_type"),
        risk_level=payload.get("risk_level"),
        min_amount=payload.get("min_amount"),
        max_amount=payload.get("max_amount"),
        department_id=payload.get("department_id"),
        risk_conclusion=payload.get("risk_conclusion"),
        is_default=bool(payload.get("is_default")),
        is_active=True,
        steps=json.dumps(normalized, ensure_ascii=False),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return {"item": {"id": row.id, "name": row.name, "steps": normalized}}


@router.post("/contracts/{contract_id}/submit", status_code=202)
def submit_approval(contract_id: int, principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    contract = db.execute(
        select(Contract).where(
            Contract.id == contract_id,
            Contract.tenant_id == principal.tenant_id,
            Contract.user_id == principal.user_id,
        )
    ).scalar_one_or_none()
    if not contract and principal.role in {"admin", "legal_manager"}:
        contract = db.execute(
            select(Contract).where(Contract.id == contract_id, Contract.tenant_id == principal.tenant_id)
        ).scalar_one_or_none()
    if not contract:
        raise HTTPException(status_code=404, detail="合同不存在或无权访问。")

    running = db.execute(
        select(ApprovalInstance).where(ApprovalInstance.contract_id == contract_id, ApprovalInstance.status == "running")
    ).scalar_one_or_none()
    if running:
        raise HTTPException(status_code=409, detail="已有运行中的审批流程")

    check = validate_contract_action(contract, "submit_approval")
    if not check.get("ok"):
        raise HTTPException(status_code=check.get("status", 409), detail=check.get("error"))

    flow = resolve_flow_for_contract(db, principal.tenant_id, contract)
    steps = flow.get("steps") or []
    if not steps:
        raise HTTPException(status_code=400, detail="审批流没有有效节点")

    instance = ApprovalInstance(
        tenant_id=principal.tenant_id,
        contract_id=contract_id,
        flow_id=flow.get("id"),
        flow_name=flow.get("name"),
        status="running",
        current_step_no=1,
        steps_snapshot=steps,
        submitted_by=principal.user_id,
    )
    db.add(instance)
    db.flush()
    first = steps[0]
    db.add(
        ApprovalTask(
            tenant_id=principal.tenant_id,
            instance_id=instance.id,
            contract_id=contract_id,
            step_no=int(first.get("step_no") or 1),
            assignee_type=first.get("assignee_type") or "role",
            assignee_value=first.get("assignee_value") or "legal_manager",
            assignee_user_id=first.get("assignee_user_id"),
            status="pending",
        )
    )
    db.add(
        ApprovalEvent(
            tenant_id=principal.tenant_id,
            instance_id=instance.id,
            contract_id=contract_id,
            event_type="submitted",
            actor_user_id=principal.user_id,
            comment="提交审批",
            metadata_json={},
        )
    )
    contract.lifecycle_status = "approval_pending"
    contract.approval_status = "pending"
    db.commit()
    return {"instanceId": instance.id, "status": "running"}


@router.get("/tasks")
def list_tasks(principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    rows = db.execute(
        select(ApprovalTask)
        .where(ApprovalTask.tenant_id == principal.tenant_id, ApprovalTask.status == "pending")
        .order_by(ApprovalTask.created_at.desc())
    ).scalars().all()
    visible = [t for t in rows if _task_visible(t, principal)]
    return {
        "items": [
            {
                "id": t.id,
                "contract_id": t.contract_id,
                "instance_id": t.instance_id,
                "step_no": t.step_no,
                "assignee_type": t.assignee_type,
                "assignee_value": t.assignee_value,
                "status": t.status,
            }
            for t in visible
        ]
    }


@router.post("/tasks/{task_id}/decision")
def decide_task(task_id: int, payload: dict, principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    task = _load_task_for_actor(db, task_id, principal, assignee_only=True)
    decision = payload.get("decision") or payload.get("action")
    comment = payload.get("comment") or ""
    if decision not in {"approve", "reject"}:
        raise HTTPException(status_code=400, detail="decision 必须是 approve/reject")

    task.status = "approved" if decision == "approve" else "rejected"
    task.comment = comment
    task.decided_by = principal.user_id
    task.decided_at = utc_now()

    instance = db.get(ApprovalInstance, task.instance_id)
    contract = db.get(Contract, task.contract_id)
    steps = parse_json(instance.steps_snapshot, []) if instance else []

    db.add(
        ApprovalEvent(
            tenant_id=principal.tenant_id,
            instance_id=task.instance_id,
            task_id=task.id,
            contract_id=task.contract_id,
            event_type=decision,
            actor_user_id=principal.user_id,
            comment=comment,
            metadata_json={},
        )
    )

    if decision == "reject":
        if instance:
            instance.status = "rejected"
        if contract:
            contract.approval_status = "rejected"
            contract.lifecycle_status = "rejected"
    else:
        next_steps = [s for s in steps if int(s.get("step_no") or 0) > task.step_no]
        if next_steps:
            nxt = sorted(next_steps, key=lambda s: int(s.get("step_no") or 0))[0]
            if instance:
                instance.current_step_no = int(nxt.get("step_no") or task.step_no + 1)
            db.add(
                ApprovalTask(
                    tenant_id=principal.tenant_id,
                    instance_id=task.instance_id,
                    contract_id=task.contract_id,
                    step_no=int(nxt.get("step_no") or task.step_no + 1),
                    assignee_type=nxt.get("assignee_type") or "role",
                    assignee_value=nxt.get("assignee_value") or "reviewer",
                    assignee_user_id=nxt.get("assignee_user_id"),
                    status="pending",
                )
            )
        else:
            if instance:
                instance.status = "approved"
            if contract:
                contract.approval_status = "approved"
                contract.lifecycle_status = "approved"
    db.commit()
    return {"updated": True, "decision": decision}


@router.post("/tasks/{task_id}/transfer")
def transfer(task_id: int, payload: dict, principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    task = _load_task_for_actor(db, task_id, principal, assignee_only=True)
    task.assignee_user_id = payload.get("toUserId") or payload.get("assignee_user_id")
    task.comment = (task.comment or "") + f"\n转办给 {task.assignee_user_id}"
    db.commit()
    return {"transferred": True}


@router.post("/tasks/{task_id}/urge")
def urge(task_id: int, payload: dict | None = None, principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    task = _load_task_for_actor(db, task_id, principal, assignee_only=True)
    db.add(
        NotificationTask(
            tenant_id=principal.tenant_id,
            user_id=task.assignee_user_id or principal.user_id,
            type="approval_urge",
            title="审批催办",
            content=f"请尽快处理审批任务 {task_id}",
            resource_type="approval_task",
            resource_id=str(task_id),
            status="unread",
        )
    )
    db.commit()
    return {"urged": True}


@router.post("/instances/{instance_id}/withdraw")
def withdraw(instance_id: int, payload: dict | None = None, principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    instance = db.get(ApprovalInstance, instance_id)
    if not instance or instance.tenant_id != principal.tenant_id:
        raise HTTPException(status_code=404, detail="实例不存在")
    if not _privileged_role(principal.role) and int(instance.submitted_by or 0) != int(principal.user_id or 0):
        raise HTTPException(status_code=403, detail="仅提交人或管理员可撤回审批。")
    require_contract_access(db, int(instance.contract_id), principal)
    instance.status = "withdrawn"
    contract = db.get(Contract, instance.contract_id)
    if contract:
        contract.approval_status = "not_submitted"
        contract.lifecycle_status = "reviewed"
    db.commit()
    return {"withdrawn": True}


@router.get("/instances/{instance_id}/events")
def events(instance_id: int, principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    _load_instance_for_view(db, instance_id, principal)
    rows = db.execute(
        select(ApprovalEvent)
        .where(ApprovalEvent.instance_id == instance_id, ApprovalEvent.tenant_id == principal.tenant_id)
        .order_by(ApprovalEvent.created_at.asc())
    ).scalars().all()
    return {
        "items": [
            {
                "id": e.id,
                "event_type": e.event_type,
                "comment": e.comment,
                "actor_user_id": e.actor_user_id,
                "created_at": e.created_at.isoformat() if e.created_at else None,
            }
            for e in rows
        ]
    }
