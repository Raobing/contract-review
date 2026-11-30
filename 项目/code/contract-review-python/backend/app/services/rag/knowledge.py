"""两路 RAG：通道 A 审查维度 + 通道 B 合同内容，置信融合。对齐 业务模型 knowledge.js。"""

from __future__ import annotations

import hashlib
import os
import re
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import VectorDocument


CHANNEL_B_SCORE_THRESHOLD = 0.5


def build_channel_a_queries(
    *,
    contract_type: str = "",
    review_points: list[str] | None = None,
    core_purposes: list[str] | None = None,
    question: str = "",
    perspective: str = "",
) -> list[str]:
    queries: list[str] = []
    perspective_suffix = f"{perspective} 立场" if perspective else ""
    if contract_type or perspective_suffix:
        queries.append(
            " ".join(
                x
                for x in [
                    contract_type,
                    perspective_suffix or "法律 风险 责任 权利义务",
                ]
                if x
            )
        )
    for point in review_points or []:
        queries.append(" ".join(x for x in [contract_type, point, perspective_suffix] if x))
    for purpose in core_purposes or []:
        queries.append(" ".join(x for x in [contract_type, purpose] if x))
    if question:
        queries.append(question.strip())
    return [q for q in queries if q]


def split_into_paragraph_groups(
    text: str,
    *,
    group_size: int = 2,
    max_chars: int = 500,
    min_chars: int = 5,
) -> list[str]:
    paras = [p.strip() for p in re.split(r"\n+", text or "") if p and p.strip()]
    groups: list[str] = []
    buf: list[str] = []
    for para in paras:
        buf.append(para)
        if len(buf) >= group_size:
            chunk = " ".join(buf)[:max_chars]
            if len(chunk) >= min_chars:
                groups.append(chunk)
            buf = []
    if buf:
        chunk = " ".join(buf)[:max_chars]
        if len(chunk) >= min_chars:
            groups.append(chunk)
    return groups


def merge_channels_with_confidence(channel_a: list[dict], channel_b: list[dict], limit: int) -> list[dict]:
    def get_key(item: dict) -> str:
        return str(item.get("content_hash") or item.get("source_id") or item.get("id") or item.get("content", "")[:64])

    def score_of(item: dict) -> float:
        return float(item.get("rerank_score") if item.get("rerank_score") is not None else item.get("score") or 0)

    merged: dict[str, dict] = {}
    for item in channel_a:
        merged[get_key(item)] = {**item, "channel": "A", "confidence_boost": False}
    for item in channel_b:
        key = get_key(item)
        existing = merged.get(key)
        if existing:
            existing["confidence_boost"] = True
            max_score = max(score_of(existing), score_of(item))
            existing["rerank_score"] = max_score + 0.05
            existing["score"] = max_score
        else:
            merged[key] = {**item, "channel": "B", "confidence_boost": False}

    values = list(merged.values())
    values.sort(key=lambda x: (not x.get("confidence_boost"), -score_of(x)))
    return values[:limit]


def _keyword_score(query: str, content: str, title: str = "") -> float:
    q_tokens = [t for t in re.split(r"\s+|，|。|、", query) if len(t) >= 2]
    if not q_tokens:
        return 0.0
    hay = f"{title}\n{content}"
    hit = sum(1 for t in q_tokens if t in hay)
    return hit / len(q_tokens)


def search_local_documents(db: Session, queries: list[str], *, limit: int, per_query_limit: int = 3, score_threshold: float = 0.0) -> list[dict]:
    if not queries:
        return []
    docs = db.execute(select(VectorDocument).limit(500)).scalars().all()
    if not docs:
        return []

    scored: list[dict] = []
    seen = set()
    for query in queries:
        local: list[tuple[float, VectorDocument]] = []
        for doc in docs:
            score = _keyword_score(query, doc.content, doc.title)
            if score >= score_threshold:
                local.append((score, doc))
        local.sort(key=lambda x: -x[0])
        for score, doc in local[:per_query_limit]:
            key = doc.content_hash or str(doc.id)
            if key in seen:
                continue
            seen.add(key)
            chunk_index = int(doc.chunk_index or 0)
            scored.append(
                {
                    "id": doc.id,
                    "source_type": doc.source_type,
                    "source_id": doc.source_id,
                    "chunk_id": f"{doc.source_id}:{chunk_index}" if doc.source_id else str(doc.id),
                    "chunk_index": chunk_index,
                    "title": doc.title,
                    "content": doc.content,
                    "content_hash": doc.content_hash,
                    "clause_id": doc.clause_id,
                    "source_name": doc.source_name,
                    "source_url": doc.source_url,
                    "law_status": doc.law_status,
                    "metadata": {"store": "local", "version": doc.law_status},
                    "score": score,
                    "rerank_score": score,
                    "retrieval": "keyword",
                    "rerank_applied": False,
                }
            )
            if len(scored) >= limit:
                return scored
    return scored


def fuse_by_rrf(*ranked_lists: list[dict], k: int = 60) -> list[dict]:
    """倒数排名融合。同一条同时出现在向量和关键词结果里时分数相加。"""
    scores: dict[str, float] = {}
    items: dict[str, dict] = {}
    for ranked in ranked_lists:
        for index, item in enumerate(ranked or []):
            key = str(item.get("content_hash") or item.get("chunk_id") or item.get("source_id") or item.get("content") or "")[:160]
            if not key:
                continue
            scores[key] = scores.get(key, 0.0) + 1.0 / (k + index + 1)
            current = items.get(key)
            if current is None:
                items[key] = {**item}
            else:
                channels = {part for part in str(current.get("retrieval") or "").split("+") if part}
                channels.update(part for part in str(item.get("retrieval") or "").split("+") if part)
                current["retrieval"] = "+".join(sorted(channels))
    fused = list(items.values())
    for item in fused:
        key = str(item.get("content_hash") or item.get("chunk_id") or item.get("source_id") or item.get("content") or "")[:160]
        item["rrf_score"] = scores.get(key, 0.0)
        item["score"] = item["rrf_score"]
    fused.sort(key=lambda row: -float(row.get("rrf_score") or 0))
    return fused


def apply_rerank(query: str, hits: list[dict], *, top_n: int) -> list[dict]:
    """用 BGE Reranker 重排。服务不可用时保留融合顺序。"""
    from app.services.rag.rerank import RerankClient

    pool = list(hits)
    if not pool:
        return []
    client = RerankClient()
    scores = client.score(query, [str(item.get("content") or "") for item in pool]) if client.enabled else None
    if not scores or len(scores) != len(pool):
        for item in pool:
            item["rerank_score"] = item.get("rerank_score") if item.get("rerank_applied") else item.get("score")
            item["rerank_applied"] = False
        return pool[:top_n]
    for item, score in zip(pool, scores):
        item["rerank_score"] = float(score)
        item["score"] = float(score)
        item["rerank_applied"] = True
    pool.sort(key=lambda row: -float(row.get("rerank_score") or 0))
    return pool[:top_n]


def search_documents(db: Session, queries: list[str], *, limit: int, per_query_limit: int = 3, score_threshold: float = 0.0) -> list[dict]:
    """向量召回与关键词召回融合，再用 Rerank 截断到 limit。"""
    settings = get_settings()
    pool_limit = max(limit * 4, limit)
    keyword_hits = search_local_documents(
        db,
        queries,
        limit=pool_limit,
        per_query_limit=max(per_query_limit, 3),
        score_threshold=score_threshold,
    )
    vector_hits: list[dict] = []
    if settings.vector_store == "milvus" and queries:
        from app.services.rag.vector_store import EmbeddingClient, EmbeddingDimensionError, MilvusStore

        try:
            embedder = EmbeddingClient()
            if embedder.enabled:
                vector_hits = MilvusStore().search(queries, limit=pool_limit, score_threshold=score_threshold)
        except EmbeddingDimensionError:
            if not settings.allow_llm_mock_effective:
                raise
            print("[rag] embedding dimension mismatch, use keyword hits")
        except Exception as exc:
            print(f"[rag] milvus search fallback to keyword: {exc}")
    fused = fuse_by_rrf(vector_hits, keyword_hits)
    query = next((item.strip() for item in queries if item and item.strip()), "")
    return apply_rerank(query, fused, top_n=limit)


def to_relevant_knowledge_item(item: dict) -> dict:
    score = item.get("rerank_score") if item.get("rerank_score") is not None else item.get("score")
    return {
        "source_type": item.get("source_type"),
        "source_id": item.get("source_id"),
        "chunk_id": item.get("chunk_id"),
        "chunk_index": item.get("chunk_index"),
        "law": item.get("title"),
        "clause": item.get("clause_id") or item.get("source_id"),
        "content": item.get("content"),
        "score": score,
        "hit_score": score,
        "source_name": item.get("source_name"),
        "source_url": item.get("source_url"),
        "law_status": item.get("law_status"),
        "version": (item.get("metadata") or {}).get("version") or item.get("law_status"),
        "metadata": item.get("metadata") or {},
        "confidence_boost": item.get("confidence_boost", False),
        "channel": item.get("channel"),
    }


def get_relevant_knowledge(db: Session, options: Any, limit: int = 8) -> list[dict]:
    settings = get_settings()
    if isinstance(options, str):
        queries = split_into_paragraph_groups(options)
        matches = search_documents(db, queries, limit=limit, per_query_limit=3)
        return [to_relevant_knowledge_item(m) for m in matches]

    options = options or {}
    channel_a_queries = build_channel_a_queries(
        contract_type=options.get("contractType") or options.get("contract_type") or "",
        review_points=options.get("reviewPoints") or options.get("review_points") or [],
        core_purposes=options.get("corePurposes") or options.get("core_purposes") or [],
        question=options.get("question") or "",
        perspective=options.get("perspective") or options.get("userPerspective") or "",
    )
    raw_text = str(options.get("text") or "").strip()
    if 5 <= len(raw_text) <= 500:
        channel_a_queries.insert(0, raw_text)

    channel_b_queries = split_into_paragraph_groups(options.get("text") or "")
    chunk_max = settings.contract_chunk_max
    if chunk_max > 0:
        channel_b_queries = channel_b_queries[:chunk_max]

    quota_a = max(1, round((limit * 2) / 3))
    quota_b = max(0, limit - quota_a)

    channel_a = (
        search_documents(db, channel_a_queries, limit=quota_a, per_query_limit=3)
        if channel_a_queries
        else []
    )
    channel_b = (
        search_documents(
            db,
            channel_b_queries,
            limit=quota_b,
            per_query_limit=1,
            score_threshold=CHANNEL_B_SCORE_THRESHOLD,
        )
        if channel_b_queries and quota_b > 0
        else []
    )
    merged = merge_channels_with_confidence(channel_a, channel_b, limit)
    # 过期法条降权
    for item in merged:
        if str(item.get("law_status") or "") in {"废止", "失效", "修订前"}:
            item["score"] = float(item.get("score") or 0) * 0.5
            item["rerank_score"] = float(item.get("rerank_score") or item.get("score") or 0) * 0.5
            item["expired"] = True
    merged.sort(key=lambda x: (not x.get("confidence_boost"), -float(x.get("rerank_score") or x.get("score") or 0)))
    active = [item for item in merged if not item.get("expired")]
    if active:
        merged = active
    return [to_relevant_knowledge_item(m) for m in merged]


def ensure_seed_knowledge(db: Session) -> None:
    count = db.execute(select(VectorDocument.id).limit(1)).scalar_one_or_none()
    if count is not None:
        return
    seeds = [
        {
            "source_type": "law",
            "source_id": "civil-509",
            "title": "民法典第五百零九条",
            "content": "当事人应当按照约定全面履行自己的义务。当事人应当遵循诚信原则，根据合同的性质、目的和交易习惯履行通知、协助、保密等义务。",
            "clause_id": "第五百零九条",
            "source_name": "中华人民共和国民法典",
        },
        {
            "source_type": "law",
            "source_id": "civil-577",
            "title": "民法典第五百七十七条",
            "content": "当事人一方不履行合同义务或者履行合同义务不符合约定的，应当承担继续履行、采取补救措施或者赔偿损失等违约责任。",
            "clause_id": "第五百七十七条",
            "source_name": "中华人民共和国民法典",
        },
        {
            "source_type": "law",
            "source_id": "civil-470",
            "title": "民法典第四百七十条",
            "content": "合同的内容由当事人约定，一般包括当事人的姓名或者名称和住所、标的、数量、质量、价款或者报酬、履行期限地点和方式、违约责任、解决争议的方法等条款。",
            "clause_id": "第四百七十条",
            "source_name": "中华人民共和国民法典",
        },
        {
            "source_type": "rule",
            "source_id": "payment-clear",
            "title": "付款条款审查规则",
            "content": "采购合同应明确付款条件、付款期限、验收通过标准及逾期付款责任，避免以收到货物笼统代替验收合格。",
            "clause_id": "付款审查",
            "source_name": "审查规则库",
        },
    ]
    for item in seeds:
        content_hash = hashlib.sha1(item["content"].encode("utf-8")).hexdigest()
        db.add(
            VectorDocument(
                tenant_id="default",
                source_type=item["source_type"],
                source_id=item["source_id"],
                title=item["title"],
                content=item["content"],
                content_hash=content_hash,
                clause_id=item["clause_id"],
                source_name=item["source_name"],
                law_status="现行",
            )
        )
    db.commit()


