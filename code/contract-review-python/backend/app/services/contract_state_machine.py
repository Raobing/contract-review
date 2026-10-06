"""合同生命周期状态机 — 逻辑对齐 业务模型 services/contractStateMachine.js"""

from __future__ import annotations

from typing import Any

TRANSITIONS = {
    "draft": ["reviewed", "terminated"],
    "uploaded": ["reviewed", "terminated"],
    "reviewed": ["approval_pending", "revision", "terminated"],
    "approval_pending": ["approved", "rejected", "revision", "terminated"],
    "approved": ["signed", "revision", "terminated"],
    "rejected": ["revision", "terminated"],
    "revision": ["reviewed", "terminated"],
    "signed": ["archived", "terminated"],
    "archived": ["revision"],
    "terminated": ["revision"],
}

ACTION_TARGET = {
    "submit_approval": "approval_pending",
    "approve": "approved",
    "reject": "rejected",
    "mark_reviewed": "reviewed",
    "mark_signed": "signed",
    "archive": "archived",
    "terminate": "terminated",
    "reopen": "revision",
}


def normalize_lifecycle(status: str | None) -> str:
    return status or "draft"


def can_transition(from_status: str | None, to_status: str) -> bool:
    source = normalize_lifecycle(from_status)
    return to_status in TRANSITIONS.get(source, [])


def validate_contract_action(contract: Any, action: str) -> dict:
    target = ACTION_TARGET.get(action)
    if not target:
        return {"ok": False, "status": 400, "error": "不支持的生命周期动作。"}

    source = normalize_lifecycle(getattr(contract, "lifecycle_status", None) if not isinstance(contract, dict) else contract.get("lifecycle_status"))
    if not can_transition(source, target):
        return {"ok": False, "status": 409, "error": f"合同状态 {source} 不允许流转到 {target}。"}

    risk_status = getattr(contract, "risk_status", None) if not isinstance(contract, dict) else contract.get("risk_status")
    approval_status = getattr(contract, "approval_status", None) if not isinstance(contract, dict) else contract.get("approval_status")

    if action == "submit_approval" and risk_status == "open":
        return {"ok": False, "status": 409, "error": "合同仍有待处理风险，不能提交审批。"}

    if action == "mark_signed":
        if approval_status != "approved":
            return {"ok": False, "status": 409, "error": "合同尚未审批通过，不能标记为已签署。"}
        if risk_status == "open":
            return {"ok": False, "status": 409, "error": "合同仍有开放风险，不能签署。"}

    return {"ok": True, "target": target}


