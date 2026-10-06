"""风控规则评估引擎：支持关键词/正则/金额/缺失条款/风险项等条件。"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import parse_json
from app.db.models import Contract, ContractRiskItem, RiskException, RiskRule
from app.services.file_extraction import ExtractError, extract_text_from_file


SEVERITY_WEIGHT = {"高": 15, "中": 8, "低": 3, "high": 15, "medium": 8, "low": 3}


def _contract_text(contract: Contract) -> str:
    if not contract.storage_path:
        return ""
    try:
        return extract_text_from_file(contract.storage_path) or ""
    except ExtractError:
        return ""


def _pre(contract: Contract) -> dict:
    return parse_json(contract.pre_analysis_data, {}) or {}


def _match_condition(cond: dict, *, text: str, pre: dict, contract: Contract, open_risks: list[ContractRiskItem]) -> tuple[bool, str]:
    """返回 (是否命中, 说明)。"""
    if not isinstance(cond, dict) or not cond:
        return False, "空条件"
    ctype = (cond.get("type") or cond.get("op") or "keyword").lower()

    if ctype in {"all", "and"}:
        kids = cond.get("conditions") or cond.get("rules") or []
        notes = []
        for kid in kids:
            ok, note = _match_condition(kid, text=text, pre=pre, contract=contract, open_risks=open_risks)
            if not ok:
                return False, f"AND 未满足: {note}"
            notes.append(note)
        return True, "; ".join(notes) if notes else "AND 全部满足"

    if ctype in {"any", "or"}:
        kids = cond.get("conditions") or cond.get("rules") or []
        for kid in kids:
            ok, note = _match_condition(kid, text=text, pre=pre, contract=contract, open_risks=open_risks)
            if ok:
                return True, f"OR 命中: {note}"
        return False, "OR 无一命中"

    if ctype == "keyword":
        keywords = cond.get("keywords") or cond.get("values") or []
        if isinstance(keywords, str):
            keywords = [keywords]
        mode = (cond.get("mode") or "any").lower()  # any | all | none
        found = [k for k in keywords if k and str(k) in text]
        if mode == "all":
            ok = len(found) == len([k for k in keywords if k])
        elif mode == "none":
            ok = len(found) == 0
        else:
            ok = len(found) > 0
        return ok, f"关键词[{mode}] 命中={found}" if ok else f"关键词[{mode}] 未命中 {keywords}"

    if ctype == "regex":
        pattern = cond.get("pattern") or cond.get("value") or ""
        try:
            hit = bool(re.search(pattern, text, flags=re.IGNORECASE | re.MULTILINE)) if pattern else False
        except re.error:
            return False, f"正则无效: {pattern}"
        return hit, f"正则命中: {pattern}" if hit else f"正则未命中: {pattern}"

    if ctype in {"missing_clause", "require_clause"}:
        clauses = cond.get("clauses") or cond.get("keywords") or []
        if isinstance(clauses, str):
            clauses = [clauses]
        missing = [c for c in clauses if c and str(c) not in text]
        ok = len(missing) > 0 if ctype == "missing_clause" else len(missing) == 0
        if ctype == "require_clause":
            return ok, ("必备条款齐全" if ok else f"缺少条款: {missing}")
        return ok, (f"缺失条款: {missing}" if ok else "条款齐全")

    if ctype in {"amount_gt", "amount_gte", "amount_lt"}:
        amount = pre.get("amount") or pre.get("contract_amount") or cond.get("fallback_amount")
        try:
            amount_f = float(amount) if amount is not None else None
        except (TypeError, ValueError):
            amount_f = None
        threshold = float(cond.get("value") or cond.get("threshold") or 0)
        if amount_f is None:
            return False, "合同金额未知"
        if ctype == "amount_gt":
            ok = amount_f > threshold
        elif ctype == "amount_gte":
            ok = amount_f >= threshold
        else:
            ok = amount_f < threshold
        return ok, f"金额 {amount_f} vs {threshold} ({ctype})"

    if ctype == "risk_status":
        expected = cond.get("value") or cond.get("status")
        ok = (contract.risk_status or "") == expected
        return ok, f"risk_status={contract.risk_status}"

    if ctype == "open_risk_count_gte":
        n = int(cond.get("value") or cond.get("threshold") or 1)
        ok = len(open_risks) >= n
        return ok, f"未关闭风险 {len(open_risks)} >= {n}"

    if ctype == "severity_exists":
        sev = str(cond.get("value") or "高")
        hit = [r for r in open_risks if (r.severity or "") == sev]
        return bool(hit), f"存在 severity={sev} 风险 {len(hit)} 条"

    if ctype == "field_equals":
        field = cond.get("field") or ""
        expected = cond.get("value")
        actual = getattr(contract, field, None) if field else None
        if actual is None:
            actual = pre.get(field)
        ok = actual == expected
        return ok, f"{field}={actual}"

    # 默认：把 condition 当关键词列表
    raw = cond.get("text") or cond.get("value")
    if raw:
        ok = str(raw) in text
        return ok, f"包含「{raw}」" if ok else f"未包含「{raw}」"
    return False, f"未知条件类型: {ctype}"


def evaluate_contract_risks(
    db: Session,
    *,
    tenant_id: str,
    contract: Contract,
) -> dict[str, Any]:
    text = _contract_text(contract)
    pre = _pre(contract)
    open_risks = (
        db.execute(
            select(ContractRiskItem).where(
                ContractRiskItem.contract_id == contract.id,
                ContractRiskItem.status == "open",
            )
        )
        .scalars()
        .all()
    )
    # 已批准例外：跳过对应 risk_item
    approved_exc = {
        r.risk_item_id
        for r in db.execute(
            select(RiskException).where(
                RiskException.contract_id == contract.id,
                RiskException.status.in_(["approved", "accepted"]),
            )
        )
        .scalars()
        .all()
        if r.risk_item_id
    }
    open_risks = [r for r in open_risks if r.id not in approved_exc]

    rules = (
        db.execute(
            select(RiskRule).where(RiskRule.tenant_id == tenant_id, RiskRule.is_active.is_(True)).order_by(RiskRule.id.asc())
        )
        .scalars()
        .all()
    )

    hits: list[dict[str, Any]] = []
    score = 0
    for rule in rules:
        cond = parse_json(rule.condition_json, {}) or {}
        matched, note = _match_condition(cond, text=text, pre=pre, contract=contract, open_risks=open_risks)
        if not matched:
            continue
        add = int(rule.score or 0)
        score += add
        action = (cond.get("action") if isinstance(cond, dict) else None) or "warn"
        hits.append(
            {
                "ruleId": rule.id,
                "name": rule.name,
                "score": add,
                "action": action,
                "note": note,
                "condition": cond,
            }
        )

    # 未关闭 AI 风险项加权
    for risk in open_risks:
        w = SEVERITY_WEIGHT.get(risk.severity or "中", 8)
        score += w
        hits.append(
            {
                "ruleId": None,
                "name": f"未关闭风险: {risk.title}",
                "score": w,
                "action": "review",
                "note": f"severity={risk.severity}",
                "riskItemId": risk.id,
            }
        )

    if score >= 60 or any(h.get("action") == "block" for h in hits):
        conclusion = "reject"
        level = "high"
    elif score >= 30:
        conclusion = "review"
        level = "medium"
    else:
        conclusion = "pass"
        level = "low"

    return {
        "score": min(score, 100),
        "conclusion": conclusion,
        "level": level,
        "summary": f"命中 {len(hits)} 条规则/风险，总分 {min(score, 100)}",
        "items": hits,
        "textLength": len(text),
        "openRiskCount": len(open_risks),
    }
