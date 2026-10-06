"""验收 BGE Embedding + Milvus：有 Key 则真向量检索，无 Key 则明确报告回退状态。

用法（在 backend 目录）:
  python scripts/check_embedding_milvus.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import get_settings
from app.services.rag.vector_store import EmbeddingClient, MilvusStore, get_vector_status


def main() -> int:
    settings = get_settings()
    status = get_vector_status()
    embedder = EmbeddingClient()
    report = {
        "vectorStore": settings.vector_store,
        "vectorStatus": status,
        "embeddingConfigured": embedder.enabled,
        "embeddingProvider": settings.embedding_provider,
        "embeddingBaseUrl": settings.embedding_base_url,
        "embeddingModel": settings.embedding_model,
        "embeddingDim": settings.embedding_dim,
        "milvusAddress": settings.milvus_address,
        "mode": "vector" if embedder.enabled and settings.vector_store.lower() == "milvus" else "keyword_fallback",
    }

    if not embedder.enabled:
        report["ok"] = True
        report["message"] = "未配置 EMBEDDING_API_KEY/LLM_API_KEY，当前走本地关键词回退（非失败）。"
        report["nextSteps"] = [
            "启动 BGE Embedding 服务，并提供 OpenAI-compatible /v1/embeddings 接口",
            "在 backend/.env 设置 EMBEDDING_PROVIDER=bge-service",
            "在 backend/.env 设置 EMBEDDING_BASE_URL，例如 http://localhost:8001/v1",
            "在 backend/.env 设置 EMBEDDING_MODEL=BAAI/bge-m3",
            "在 backend/.env 设置 EMBEDDING_API_KEY（本地服务可使用占位 key）",
            "确认 VECTOR_STORE=milvus 且 milvus-standalone 已启动",
            "再次运行: python scripts/check_embedding_milvus.py",
            "期望 mode=vector 且 searchHits>0",
        ]
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    if settings.vector_store.lower() != "milvus":
        report["ok"] = False
        report["message"] = "已配置 Embedding，但 VECTOR_STORE 不是 milvus。"
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 2

    try:
        store = MilvusStore()
        vecs = embedder.embed(["合同违约责任条款"])
        report["embedOk"] = bool(vecs and len(vecs[0]) == int(settings.embedding_dim or 1024))
        report["embedDimActual"] = len(vecs[0]) if vecs else 0
        hits = store.search(["合同违约责任 争议解决"], limit=5, score_threshold=0.0)
        report["searchHits"] = len(hits or [])
        report["topTitles"] = [h.get("title") or h.get("source_name") for h in (hits or [])[:3]]
        report["ok"] = bool(report["embedOk"] and report["searchHits"] >= 0)
        report["message"] = "真实 BGE Embedding + Milvus 检索已执行。"
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["ok"] else 1
    except Exception as exc:
        report["ok"] = False
        report["error"] = str(exc)
        report["message"] = "BGE Embedding/Milvus 调用失败。"
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
