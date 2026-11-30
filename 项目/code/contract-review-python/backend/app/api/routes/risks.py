from __future__ import annotations

from datetime import datetime

from app.utils.dt import utc_now

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import Principal, parse_json, require_principal
from app.db.models import Contract, ContractRiskItem
from app.db.session import get_db

router = APIRouter(prefix="/risks", tags=["risks"])


@router.post("/contracts/{contract_id}/sync-from-analysis")
def sync_from_analysis(contract_id: int, principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    contract = db.execute(
        select(Contract).where(Contract.id == contract_id, Contract.tenant_id == principal.tenant_id)
    ).scalar_one_or_none()
    if not contract:
        raise HTTPException(status_code=404, detail="合同不存在或无权访问。")
    if contract.user_id and int(contract.user_id) != int(principal.user_id) and principal.role not in {"admin", "legal_manager"}:
        raise HTTPException(status_code=404, detail="合同不存在或无权访问。")

    analysis = parse_json(contract.analysis_result or contract.analysis_partial_result, {})
    dispute_points = analysis.get("dispute_points") or []
    hard_violations = analysis.get("hard_violations") or []
    rows = [
        *[
            {
                "source_type": "ai_review",
                "severity": item.get("severity") or "中",
                "title": item.get("title") or "未命名风险",
                "description": item.get("dispute_rationale") or item.get("plain_language") or item.get("original_clause") or "",
                "suggestion": item.get("legal_reference") or "",
            }
            for item in dispute_points
        ],
        *[
            {
                "source_type": "rule_engine",
                "severity": item.get("severity") or "高",
                "title": item.get("description") or item.get("title") or "硬性合规风险",
                "description": item.get("detail") or item.get("description") or "",
                "suggestion": item.get("suggestion") or "",
            }
            for item in hard_violations
        ],
    ]

    open_items = db.execute(
        select(ContractRiskItem).where(
            ContractRiskItem.tenant_id == principal.tenant_id,
            ContractRiskItem.contract_id == contract_id,
            ContractRiskItem.status == "open",
        )
    ).scalars().all()
    for item in open_items:
        db.delete(item)

    for row in rows:
        db.add(
            ContractRiskItem(
                tenant_id=principal.tenant_id,
                contract_id=contract_id,
                owner_user_id=principal.user_id,
                status="open",
                **row,
            )
        )
    contract.risk_status = "open" if rows else "cleared"
    contract.updated_at = utc_now()
    db.commit()
    return {"synced": len(rows)}


@router.get("/contracts/{contract_id}")
def list_risks(contract_id: int, principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    rows = db.execute(
        select(ContractRiskItem)
        .where(ContractRiskItem.tenant_id == principal.tenant_id, ContractRiskItem.contract_id == contract_id)
        .order_by(ContractRiskItem.created_at.desc())
    ).scalars().all()
    return {
        "items": [
            {
                "id": r.id,
                "title": r.title,
                "severity": r.severity,
                "status": r.status,
                "description": r.description,
                "suggestion": r.suggestion,
                "source_type": r.source_type,
            }
            for r in rows
        ]
    }


@router.patch("/{risk_id}")
def patch_risk(risk_id: int, payload: dict, principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    status = payload.get("status")
    comment = payload.get("comment")
    if status not in {"open", "accepted", "ignored", "resolved"}:
        raise HTTPException(status_code=400, detail="风险状态不合法。")
    risk = db.execute(
        select(ContractRiskItem).where(ContractRiskItem.id == risk_id, ContractRiskItem.tenant_id == principal.tenant_id)
    ).scalar_one_or_none()
    if not risk:
        raise HTTPException(status_code=404, detail="风险项不存在。")
    if risk.owner_user_id and int(risk.owner_user_id) != int(principal.user_id) and principal.role not in {"admin", "legal_manager"}:
        raise HTTPException(status_code=403, detail="无权处理该风险项。")

    risk.status = status
    if comment:
        risk.description = f"{risk.description or ''}\n\n处理备注：{comment}"
    if status in {"resolved", "ignored", "accepted"}:
        risk.resolved_by = principal.user_id
        risk.resolved_at = utc_now()

    open_count = db.execute(
        select(func.count())
        .select_from(ContractRiskItem)
        .where(
            ContractRiskItem.tenant_id == principal.tenant_id,
            ContractRiskItem.contract_id == risk.contract_id,
            ContractRiskItem.status == "open",
            ContractRiskItem.id != risk.id,
        )
    ).scalar_one()
    if status == "open":
        open_count += 1
    contract = db.get(Contract, risk.contract_id)
    if contract:
        contract.risk_status = "open" if open_count > 0 else "cleared"
    db.commit()
    return {"updated": True, "remaining_open": open_count}
