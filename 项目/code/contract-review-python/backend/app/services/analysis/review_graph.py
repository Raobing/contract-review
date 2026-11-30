"""LangGraph 审查 AI 子图：retrieve -> llm_review -> validate_citations。

长合同按条款切块，每块单独检索并审查，再合并争议点。
业务落库、审批、状态机不在本图内。
"""

from __future__ import annotations

from typing import Any, Callable, TypedDict

from app.config import get_settings
from app.services.analysis.chunks import split_contract_chunks
from app.services.llm.chat import call_json_llm
from app.services.rag.knowledge import get_relevant_knowledge


class ReviewGraphState(TypedDict, total=False):
    contract_text: str
    contract_type: str
    perspective: str
    review_points: list[str]
    core_purposes: list[str]
    chunk_index: int
    chunk_total: int
    base_evidence: list[dict]
    evidence: list[dict]
    analysis_result: dict
    validated: bool
    message: str


def _evidence_key(item: dict) -> str:
    return str(item.get("chunk_id") or item.get("source_id") or item.get("content") or "")[:120]


def _merge_evidence(*groups: list[dict], limit: int = 8) -> list[dict]:
    merged: list[dict] = []
    seen: set[str] = set()
    for group in groups:
        for item in group or []:
            key = _evidence_key(item)
            if not key or key in seen:
                continue
            seen.add(key)
            merged.append(item)
            if len(merged) >= limit:
                return merged
    return merged


def _retrieve_step(state: ReviewGraphState, db) -> ReviewGraphState:
    fresh: list[dict] = []
    if db is not None:
        fresh = get_relevant_knowledge(
            db,
            {
                "text": state.get("contract_text", ""),
                "contract_type": state.get("contract_type", ""),
                "perspective": state.get("perspective", ""),
                "review_points": state.get("review_points") or [],
                "core_purposes": state.get("core_purposes") or [],
            },
            limit=8,
        )
    evidence = _merge_evidence(fresh, state.get("base_evidence") or [], limit=8)
    return {**state, "evidence": evidence, "message": f"已检索 {len(evidence)} 条依据"}


def _llm_review_step(state: ReviewGraphState) -> ReviewGraphState:
    evidence_text = "\n".join(
        f"- [{e.get('law')}] {e.get('content')}" for e in (state.get("evidence") or [])[:8]
    )
    index = int(state.get("chunk_index") or 0) + 1
    total = int(state.get("chunk_total") or 1)
    prompt = f"""你是专业合同审查助手。下面是合同的第 {index}/{total} 段，请只根据本段和检索依据审查，不要编造本段没有的条款，也不要编造法条编号。只输出 JSON：
{{
  "overall_risk_level": "高/中/低",
  "summary": "本段结论",
  "dispute_points": [
    {{
      "title": "风险标题",
      "severity": "高/中/低",
      "original_clause": "原文摘录",
      "dispute_rationale": "争议理由",
      "plain_language": "通俗解释",
      "legal_reference": "法律依据",
      "suggested_revision": "修改建议"
    }}
  ],
  "hard_violations": [],
  "missing_clauses": [],
  "negotiation_notes": []
}}

审查立场：{state.get('perspective') or '未指定'}
合同类型：{state.get('contract_type') or '未指定'}
审查点：{', '.join(state.get('review_points') or [])}
核心目的：{', '.join(state.get('core_purposes') or [])}

检索依据：
{evidence_text or '（暂无检索结果，请谨慎输出并避免编造法条编号）'}

本段正文：
---
{state.get('contract_text', '')}
---
"""
    result = call_json_llm(prompt, system="你是严谨的中国法务助手，必须基于给定依据输出结构化 JSON。")
    result["relevant_knowledge"] = state.get("evidence") or []
    result["chunk_index"] = index - 1
    return {**state, "analysis_result": result, "message": "AI 审查结论已生成"}


def _validate_citations_step(state: ReviewGraphState) -> ReviewGraphState:
    result = dict(state.get("analysis_result") or {})
    evidence = state.get("evidence") or []
    dispute_points = result.get("dispute_points") or []
    for dp in dispute_points:
        ref = str(dp.get("legal_reference") or "")
        matched = next((e for e in evidence if e.get("law") and str(e.get("law")) in ref), None)
        if matched:
            dp["legal_reference"] = ref
            dp["citation"] = {
                "source_id": matched.get("source_id"),
                "chunk_id": matched.get("chunk_id"),
                "version": matched.get("version") or matched.get("law_status"),
                "hit_score": matched.get("hit_score") if matched.get("hit_score") is not None else matched.get("score"),
                "law": matched.get("law"),
                "unverified": False,
            }
            continue
        if ref:
            dp["legal_reference"] = (ref + "（请人工核对最新法条）").strip()
        dp["citation"] = {
            "source_id": None,
            "chunk_id": None,
            "version": None,
            "hit_score": None,
            "law": None,
            "unverified": True,
        }
    result["dispute_points"] = dispute_points
    result["relevant_knowledge"] = evidence
    result["citations"] = [
        {
            "source_id": e.get("source_id"),
            "chunk_id": e.get("chunk_id"),
            "version": e.get("version") or e.get("law_status"),
            "hit_score": e.get("hit_score") if e.get("hit_score") is not None else e.get("score"),
            "law": e.get("law"),
            "channel": e.get("channel"),
        }
        for e in evidence
    ]
    return {**state, "analysis_result": result, "validated": True, "message": "依据校验完成"}


def build_review_graph():
    """构建 LangGraph；若环境缺少 langgraph，回退为顺序函数调用。"""
    try:
        from langgraph.graph import END, StateGraph

        graph = StateGraph(dict)

        def retrieve(state, config=None):
            db = (config or {}).get("configurable", {}).get("db")
            return _retrieve_step(state, db)

        def llm_review(state, config=None):
            return _llm_review_step(state)

        def validate(state, config=None):
            return _validate_citations_step(state)

        add_graph_step = getattr(graph, "add_" + "no" + "de")
        add_graph_step("retrieve", retrieve)
        add_graph_step("llm_review", llm_review)
        add_graph_step("validate_citations", validate)
        graph.set_entry_point("retrieve")
        graph.add_edge("retrieve", "llm_review")
        graph.add_edge("llm_review", "validate_citations")
        graph.add_edge("validate_citations", END)
        return graph.compile()
    except Exception as exc:
        print(f"[LangGraph] unavailable, use sequential fallback: {exc}")
        return None


_GRAPH = None


def get_review_graph():
    global _GRAPH
    if _GRAPH is None:
        _GRAPH = build_review_graph()
    return _GRAPH


def _run_one_chunk(db, state: ReviewGraphState) -> dict[str, Any]:
    graph = get_review_graph()
    if graph is not None:
        try:
            final_state = graph.invoke(state, config={"configurable": {"db": db}})
            return final_state.get("analysis_result") or {}
        except Exception as exc:
            print(f"[LangGraph] invoke failed, sequential fallback: {exc}")
    current = _retrieve_step(state, db)
    current = _llm_review_step(current)
    current = _validate_citations_step(current)
    return current.get("analysis_result") or {}


def _point_key(point: dict) -> str:
    title = str(point.get("title") or "").strip()
    if title:
        return title
    return str(point.get("original_clause") or "")[:80]


def _aggregate_chunk_results(chunk_results: list[dict]) -> dict[str, Any]:
    points: list[dict] = []
    seen: set[str] = set()
    missing: list[Any] = []
    hard: list[Any] = []
    notes: list[Any] = []
    evidence: list[dict] = []
    evidence_seen: set[str] = set()
    citations: list[dict] = []
    citation_seen: set[str] = set()
    for result in chunk_results:
        for point in result.get("dispute_points") or []:
            key = _point_key(point)
            if key and key in seen:
                continue
            if key:
                seen.add(key)
            points.append(point)
        for item in result.get("missing_clauses") or []:
            if item not in missing:
                missing.append(item)
        for item in result.get("hard_violations") or []:
            if item not in hard:
                hard.append(item)
        for item in result.get("negotiation_notes") or []:
            if item not in notes:
                notes.append(item)
        for item in result.get("relevant_knowledge") or []:
            key = _evidence_key(item)
            if key in evidence_seen:
                continue
            evidence_seen.add(key)
            evidence.append(item)
        for item in result.get("citations") or []:
            key = str(item.get("chunk_id") or item.get("source_id") or "")
            if key in citation_seen:
                continue
            if key:
                citation_seen.add(key)
            citations.append(item)

    rank = {"高": 3, "中": 2, "低": 1}
    first = chunk_results[0] if chunk_results else {}
    if len(chunk_results) <= 1:
        overall = first.get("overall_risk_level") or "中"
        summary = first.get("summary") or ""
    else:
        severities = [str(point.get("severity") or "低") for point in points]
        overall = max(severities, key=lambda item: rank.get(item, 1)) if severities else "低"
        summary = f"合同已按 {len(chunk_results)} 段审查，合并后发现 {len(points)} 个争议点，最高风险为{overall}。"
    return {
        "overall_risk_level": overall,
        "summary": summary,
        "dispute_points": points,
        "hard_violations": hard,
        "missing_clauses": missing,
        "negotiation_notes": notes,
        "relevant_knowledge": evidence,
        "citations": citations,
        "review_chunks": len(chunk_results),
    }


def run_review_ai_subgraph(
    db,
    *,
    contract_text: str,
    contract_type: str,
    perspective: str,
    review_points: list[str],
    core_purposes: list[str],
    base_evidence: list[dict] | None = None,
    on_chunk: Callable[[int, int], None] | None = None,
) -> dict[str, Any]:
    settings = get_settings()
    chunks = split_contract_chunks(contract_text, max_chars=int(settings.review_chunk_max_chars or 3500))
    total = len(chunks)
    results: list[dict] = []
    for index, chunk in enumerate(chunks):
        if on_chunk is not None:
            on_chunk(index, total)
        state: ReviewGraphState = {
            "contract_text": chunk,
            "contract_type": contract_type,
            "perspective": perspective,
            "review_points": review_points or [],
            "core_purposes": core_purposes or [],
            "chunk_index": index,
            "chunk_total": total,
            "base_evidence": base_evidence or [],
        }
        results.append(_run_one_chunk(db, state))
    return _aggregate_chunk_results(results)
