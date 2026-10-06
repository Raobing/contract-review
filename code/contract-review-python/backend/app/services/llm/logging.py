"""LLM 调用日志写入（对齐 业务模型 llm_call_logs）。"""

from __future__ import annotations

from typing import Any, Optional

from app.db.models import LlmCallLog
from app.db.session import get_session_factory


def record_llm_call(
    *,
    feature: str,
    model: str | None,
    status: str,
    latency_ms: int | None = None,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    total_tokens: int = 0,
    error_message: str | None = None,
    request_id: str | None = None,
    tenant_id: str = "default",
    user_id: int | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    try:
        db = get_session_factory()()
        try:
            db.add(
                LlmCallLog(
                    tenant_id=tenant_id or "default",
                    user_id=user_id,
                    feature=feature or "unknown",
                    model=model,
                    status=status,
                    latency_ms=latency_ms,
                    prompt_tokens=int(prompt_tokens or 0),
                    completion_tokens=int(completion_tokens or 0),
                    total_tokens=int(total_tokens or (prompt_tokens or 0) + (completion_tokens or 0)),
                    request_id=request_id,
                    error_message=(error_message or "")[:2000] or None,
                    metadata_json=metadata,
                )
            )
            db.commit()
        finally:
            db.close()
    except Exception as exc:
        print(f"[LLM] Failed to write llm_call_logs: {exc}")


def extract_usage(result: Any) -> tuple[int, int, int]:
    """从 LangChain AIMessage 提取 token usage。"""
    meta = getattr(result, "usage_metadata", None) or {}
    if isinstance(meta, dict) and meta:
        prompt = int(meta.get("input_tokens") or meta.get("prompt_tokens") or 0)
        completion = int(meta.get("output_tokens") or meta.get("completion_tokens") or 0)
        total = int(meta.get("total_tokens") or (prompt + completion))
        return prompt, completion, total
    resp_meta = getattr(result, "response_metadata", None) or {}
    token_usage = resp_meta.get("token_usage") or resp_meta.get("usage") or {}
    if isinstance(token_usage, dict):
        prompt = int(token_usage.get("prompt_tokens") or token_usage.get("input_tokens") or 0)
        completion = int(token_usage.get("completion_tokens") or token_usage.get("output_tokens") or 0)
        total = int(token_usage.get("total_tokens") or (prompt + completion))
        return prompt, completion, total
    return 0, 0, 0


