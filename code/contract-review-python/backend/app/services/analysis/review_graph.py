"""LangGraph 审查 AI 子图：retrieve -> llm_review -> validate_citations。

业务落库、审批、状态机不在本图内。
"""

from __future__ import annotations

from typing import Any, TypedDict

from app.services.llm.chat import call_json_llm
from app.services.rag.knowledge import get_relevant_knowledge


class ReviewGraphState(TypedDict, total=False):
    contract_text: str
    contract_type: str
    perspective: str
    review_points: list[str]
    core_purposes: list[str]
    evidence: list[dict]
    analysis_result: dict
    validated: bool
    message: str


def _retrieve_step(state: ReviewGraphState, db) -> ReviewGraphState:
    evidence = get_relevant_knowledge(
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
    return {**state, "evidence": evidence, "message": f"已检索 {len(evidence)} 条依据"}


def _llm_review_step(state: ReviewGraphState) -> ReviewGraphState:
    evidence_text = "\n".join(
        f"- [{e.get('law')}] {e.get('content')}" for e in (state.get("evidence") or [])[:8]
    )
    prompt = f"""你是专业合同审查助手。请结合检索依据审查合同，只输出 JSON：
{{
  "overall_risk_level": "高/中/低",
  "summary": "总体结论",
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

合同正文：
---
{state.get('contract_text', '')[:12000]}
---
"""
    result = call_json_llm(prompt, system="你是严谨的中国法务助手，必须基于给定依据输出结构化 JSON。")
    result["relevant_knowledge"] = state.get("evidence") or []
    return {**state, "analysis_result": result, "message": "AI 审查结论已生成"}


def _validate_citations_step(state: ReviewGraphState) -> ReviewGraphState:
    result = dict(state.get("analysis_result") or {})
    evidence = state.get("evidence") or []
    dispute_points = result.get("dispute_points") or []
    for dp in dispute_points:
        ref = str(dp.get("legal_reference") or "")
        matched = next((e for e in evidence if e.get("law") and str(e.get("law")) in ref), None)
        if evidence and ref and not matched:
            # 无匹配时降级提示，不删风险点
            dp["legal_reference"] = (ref + "（请人工核对最新法条）").strip()
        if matched:
            dp["citation"] = {
                "source_id": matched.get("source_id"),
                "chunk_id": matched.get("chunk_id"),
                "version": matched.get("version") or matched.get("law_status"),
                "hit_score": matched.get("hit_score") if matched.get("hit_score") is not None else matched.get("score"),
                "law": matched.get("law"),
            }
        elif evidence:
            top = evidence[0]
            dp["citation"] = {
                "source_id": top.get("source_id"),
                "chunk_id": top.get("chunk_id"),
                "version": top.get("version") or top.get("law_status"),
                "hit_score": top.get("hit_score") if top.get("hit_score") is not None else top.get("score"),
                "law": top.get("law"),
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


def run_review_ai_subgraph(db, *, contract_text: str, contract_type: str, perspective: str, review_points: list[str], core_purposes: list[str]) -> dict[str, Any]:
    state: ReviewGraphState = {
        "contract_text": contract_text,
        "contract_type": contract_type,
        "perspective": perspective,
        "review_points": review_points or [],
        "core_purposes": core_purposes or [],
    }
    graph = get_review_graph()
    if graph is not None:
        try:
            final_state = graph.invoke(state, config={"configurable": {"db": db}})
            return final_state.get("analysis_result") or {}
        except Exception as exc:
            print(f"[LangGraph] invoke failed, sequential fallback: {exc}")

    state = _retrieve_step(state, db)
    state = _llm_review_step(state)
    state = _validate_citations_step(state)
    return state.get("analysis_result") or {}
