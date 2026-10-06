"""LangChain LLM 封装：Chat / JSON 结构化输出 / 开发 mock / 生产禁止静默回退。"""

from __future__ import annotations

import json
import re
import time
import uuid
from typing import Any

from app.config import get_settings
from app.services.llm.logging import extract_usage, record_llm_call


class LlmNotConfiguredError(RuntimeError):
    """生产环境未配置 LLM_API_KEY。"""


class LlmCallError(RuntimeError):
    """生产环境 LLM 调用失败（不回退 mock）。"""


def _strip_code_fence(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


def call_json_llm(
    prompt: str,
    *,
    system: str | None = None,
    feature: str = "json_llm",
    tenant_id: str = "default",
    user_id: int | None = None,
) -> dict[str, Any]:
    settings = get_settings()
    request_id = uuid.uuid4().hex[:16]
    started = time.perf_counter()

    if not settings.has_llm:
        if not settings.allow_llm_mock_effective:
            record_llm_call(
                feature=feature,
                model=settings.llm_model,
                status="failed",
                latency_ms=int((time.perf_counter() - started) * 1000),
                error_message="LLM_API_KEY 未配置",
                request_id=request_id,
                tenant_id=tenant_id,
                user_id=user_id,
                metadata={"mode": "unconfigured"},
            )
            raise LlmNotConfiguredError("生产环境必须配置 LLM_API_KEY，禁止静默 mock。")
        result = _mock_json_from_prompt(prompt)
        record_llm_call(
            feature=feature,
            model="mock",
            status="mock",
            latency_ms=int((time.perf_counter() - started) * 1000),
            request_id=request_id,
            tenant_id=tenant_id,
            user_id=user_id,
            metadata={"mode": "mock"},
        )
        return result

    try:
        from langchain_openai import ChatOpenAI
        from langchain_core.messages import HumanMessage, SystemMessage

        llm = ChatOpenAI(
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
            model=settings.llm_model,
            temperature=0.1,
            timeout=settings.llm_timeout_ms / 1000,
        )
        messages = []
        if system:
            messages.append(SystemMessage(content=system))
        messages.append(HumanMessage(content=prompt))
        result = llm.invoke(messages)
        content = _strip_code_fence(str(result.content))
        parsed = json.loads(content)
        prompt_tokens, completion_tokens, total_tokens = extract_usage(result)
        record_llm_call(
            feature=feature,
            model=settings.llm_model,
            status="success",
            latency_ms=int((time.perf_counter() - started) * 1000),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            request_id=request_id,
            tenant_id=tenant_id,
            user_id=user_id,
            metadata={"mode": "live"},
        )
        return parsed
    except (LlmNotConfiguredError, LlmCallError):
        raise
    except Exception as exc:
        latency_ms = int((time.perf_counter() - started) * 1000)
        record_llm_call(
            feature=feature,
            model=settings.llm_model,
            status="failed",
            latency_ms=latency_ms,
            error_message=str(exc),
            request_id=request_id,
            tenant_id=tenant_id,
            user_id=user_id,
            metadata={"mode": "live"},
        )
        if not settings.allow_llm_mock_effective:
            raise LlmCallError(f"LLM 调用失败: {exc}") from exc
        print(f"[LLM] fallback to mock: {exc}")
        return _mock_json_from_prompt(prompt)


def _mock_json_from_prompt(prompt: str) -> dict[str, Any]:
    lower = prompt.lower()
    if "potential_parties" in prompt or "contract_type" in prompt:
        return {
            "contract_type": "采购合同",
            "potential_parties": ["甲方", "买方", "卖方"],
            "suggested_review_points": ["付款条件", "交付验收", "违约责任", "争议解决"],
            "suggested_core_purposes": ["识别付款与交付风险", "提出可落地修改建议"],
        }
    if "dispute_points" in prompt or "审查" in prompt:
        return {
            "overall_risk_level": "中",
            "summary": "合同主体与付款条款基本完整，但验收标准与逾期责任表述偏笼统。",
            "dispute_points": [
                {
                    "title": "付款节点约定不明确",
                    "severity": "高",
                    "original_clause": "甲方应在收到货物后支付货款。",
                    "dispute_rationale": "未明确验收通过条件与付款期限，易产生履约争议。",
                    "plain_language": "建议明确验收标准和付款天数。",
                    "legal_reference": "民法典合同编关于全面履行与付款义务的规定",
                    "suggested_revision": "甲方应在验收合格后 15 个工作日内支付货款。",
                },
                {
                    "title": "违约责任不对等",
                    "severity": "中",
                    "original_clause": "乙方逾期交货的，按日承担违约金。",
                    "dispute_rationale": "仅约定卖方逾期，未对买方逾期付款设置对应责任。",
                    "plain_language": "建议补充买方逾期付款违约责任。",
                    "legal_reference": "民法典违约责任相关条款",
                    "suggested_revision": "任一方逾期履行，按应付未付款或逾期交货金额的万分之五/日计付违约金。",
                },
            ],
            "hard_violations": [],
            "missing_clauses": ["不可抗力", "保密条款"],
            "negotiation_notes": ["可优先谈付款节点与验收标准"],
        }
    if "回答" in prompt or "qa" in lower:
        return {"answer": "根据已检索依据，建议结合合同付款与验收条款综合判断。", "citations": []}
    return {"result": "ok", "raw_prompt_hint": prompt[:80]}
