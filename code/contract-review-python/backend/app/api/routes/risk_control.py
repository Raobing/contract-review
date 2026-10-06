"""风控中心相关路由。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import Principal, dumps_json, parse_json, require_principal
from app.db.models import Contract, RiskAssessment, RiskException, RiskRule
from app.db.session import get_db
from app.services.access import can_access_contract, require_tenant_row
from app.services.domain_services import build_risk_dashboard
from app.services.risk_engine import evaluate_contract_risks

router = APIRouter(tags=["risk-control"])

DEFAULT_RULES = [
    {
        "name": "无限责任/高额违约金关键词",
        "score": 25,
        "condition": {"type": "keyword", "mode": "any", "keywords": ["无限责任", "全部损失", "惩罚性违约金", "最高额担保"]},
    },
    {
        "name": "缺少争议解决条款",
        "score": 20,
        "condition": {"type": "missing_clause", "clauses": ["争议解决", "仲裁", "管辖"]},
    },
    {
        "name": "高严重度未关闭风险",
        "score": 0,
        "condition": {"type": "severity_exists", "value": "高", "action": "review"},
    },
    {
        "name": "未关闭风险≥3",
        "score": 15,
        "condition": {"type": "open_risk_count_gte", "value": 3},
    },
]


def _ensure_default_rules(db: Session, tenant_id: str) -> None:
    existing = db.execute(select(RiskRule.id).where(RiskRule.tenant_id == tenant_id).limit(1)).scalar_one_or_none()
    if existing is not None:
        return
    for item in DEFAULT_RULES:
        db.add(
            RiskRule(
                tenant_id=tenant_id,
                name=item["name"],
                score=int(item["score"]),
                condition_json=dumps_json(item["condition"]),
                is_active=True,
            )
        )
    db.commit()


@router.get("/risk-control/rules")
def risk_rules(principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    rows = db.execute(select(RiskRule).where(RiskRule.tenant_id == principal.tenant_id)).scalars().all()
    return {
        "items": [
            {
                "id": r.id,
                "name": r.name,
                "score": r.score,
                "is_active": r.is_active,
                "condition_json": parse_json(r.condition_json, {}),
                "action": "warn",
            }
            for r in rows
        ]
    }


@router.post("/risk-control/rules")
def create_rule(payload: dict, principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    row = RiskRule(
        tenant_id=principal.tenant_id,
        name=payload.get("name") or "规则",
        score=int(payload.get("score") or 10),
        condition_json=dumps_json(payload.get("condition_json") or payload.get("condition") or {}),
    )
    db.add(row)
    db.commit()
    return {"id": row.id}


@router.patch("/risk-control/rules/{rid}")
def patch_rule(rid: int, payload: dict, principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    row = require_tenant_row(db.get(RiskRule, rid), principal, entity="risk_rule")
    if "name" in payload:
        row.name = payload["name"]
    if "is_active" in payload:
        row.is_active = bool(payload["is_active"])
    if "condition_json" in payload:
        row.condition_json = dumps_json(payload["condition_json"])
    if "score" in payload:
        row.score = int(payload["score"] or row.score)
    db.commit()
    return {"updated": True}


@router.post("/risk-control/contracts/{contract_id}/assess")
def assess(contract_id: int, principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    contract = db.get(Contract, contract_id)
    if not can_access_contract(contract, principal):
        raise HTTPException(status_code=404, detail="Contract not found.")
    assert contract is not None
    _ensure_default_rules(db, principal.tenant_id or "default")
    result = evaluate_contract_risks(db, tenant_id=principal.tenant_id or "default", contract=contract)
    score = int(result["score"])
    conclusion = str(result["conclusion"])
    row = RiskAssessment(
        tenant_id=principal.tenant_id,
        contract_id=contract_id,
        score=score,
        conclusion=conclusion,
        status="active",
        detail_json=dumps_json(result.get("items") or []),
    )
    db.add(row)
    if conclusion == "pass":
        contract.risk_status = "cleared"
    elif conclusion == "reject":
        contract.risk_status = "blocked"
    else:
        contract.risk_status = "open"
    db.commit()
    item = {
        "id": row.id,
        "contract_id": contract_id,
        "score": score,
        "conclusion": conclusion,
        "level": result.get("level") or ("low" if score < 30 else "medium"),
        "summary": result.get("summary") or "风控评估完成",
        "items": result.get("items") or [],
    }
    return {"assessmentId": row.id, "score": score, "conclusion": conclusion, "item": item}


@router.get("/risk-control/contracts/{contract_id}/assessment")
def get_assessment(contract_id: int, principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    row = (
        db.execute(select(RiskAssessment).where(RiskAssessment.contract_id == contract_id).order_by(RiskAssessment.assessed_at.desc()))
        .scalars()
        .first()
    )
    if not row:
        return {"item": None}
    return {
        "item": {
            "id": row.id,
            "contract_id": row.contract_id,
            "score": row.score,
            "conclusion": row.conclusion,
            "level": "high" if row.score >= 60 else ("medium" if row.score >= 30 else "low"),
            "summary": f"风控评估完成（{row.conclusion}）",
            "items": parse_json(row.detail_json, []) or [],
        }
    }


@router.get("/risk-control/assessments")
def assessments(principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    rows = db.execute(select(RiskAssessment).where(RiskAssessment.tenant_id == principal.tenant_id)).scalars().all()
    return {
        "items": [
            {
                "id": r.id,
                "contract_id": r.contract_id,
                "score": r.score,
                "conclusion": r.conclusion,
                "level": "low" if r.score < 30 else "medium",
                "summary": "风控评估完成",
                "items": parse_json(r.detail_json, []) or [],
            }
            for r in rows
        ]
    }


@router.get("/risk-control/exceptions")
def exceptions(principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    rows = db.execute(select(RiskException).where(RiskException.tenant_id == principal.tenant_id)).scalars().all()
    return {"items": [{"id": r.id, "contract_id": r.contract_id, "reason": r.reason, "status": r.status} for r in rows]}


@router.post("/risk-control/exceptions")
def create_exception(payload: dict, principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    row = RiskException(
        tenant_id=principal.tenant_id,
        contract_id=int(payload.get("contract_id")),
        risk_item_id=payload.get("risk_item_id"),
        reason=payload.get("reason") or "",
        created_by=principal.user_id,
    )
    db.add(row)
    db.commit()
    return {"id": row.id}


@router.post("/risk-control/exceptions/{eid}/decision")
def decide_exception(eid: int, payload: dict, principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    row = require_tenant_row(db.get(RiskException, eid), principal, entity="risk_exception")
    row.status = payload.get("decision") or payload.get("status") or "approved"
    row.decided_by = principal.user_id
    row.decision_comment = payload.get("comment")
    db.commit()
    return {"updated": True}


@router.get("/risk-control/dashboard")
def risk_dashboard(principal: Principal = Depends(require_principal), db: Session = Depends(get_db)):
    return build_risk_dashboard(db, principal.tenant_id)
