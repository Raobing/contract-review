"""BGE Embedding 客户端与 Milvus 向量存储（对齐 业务模型 collection schema）。"""

from __future__ import annotations

from typing import Any, Iterator

from app.config import get_settings


class EmbeddingNotConfiguredError(RuntimeError):
    pass


class EmbeddingDimensionError(RuntimeError):
    """查询向量维度与 EMBEDDING_DIM 不一致。禁止静默截断或补零。"""


def _mock_vector(text: str, dim: int) -> list[float]:
    return [float((hash(f"{text}:{i}") % 997) / 997.0) for i in range(dim)]


class EmbeddingClient:
    def __init__(self) -> None:
        self.settings = get_settings()

    @property
    def enabled(self) -> bool:
        return bool(self.settings.embedding_api_key or self.settings.llm_api_key)

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        dim = int(self.settings.embedding_dim or 1024)
        if not self.enabled:
            if not self.settings.allow_llm_mock_effective:
                raise EmbeddingNotConfiguredError("生产环境必须配置 Embedding/LLM API Key，禁止伪向量回退。")
            return [_mock_vector(t, dim) for t in texts]
        try:
            from openai import OpenAI

            client = OpenAI(
                api_key=self.settings.embedding_api_key or self.settings.llm_api_key,
                base_url=self.settings.embedding_base_url or self.settings.llm_base_url,
            )
            resp = client.embeddings.create(model=self.settings.embedding_model, input=texts)
            vectors = [list(item.embedding) for item in resp.data]
            out: list[list[float]] = []
            for vec in vectors:
                if len(vec) != dim:
                    raise EmbeddingDimensionError(
                        f"Embedding 维度 {len(vec)} 与 EMBEDDING_DIM={dim} 不一致"
                    )
                out.append(vec)
            return out
        except Exception as exc:
            if not self.settings.allow_llm_mock_effective:
                raise EmbeddingNotConfiguredError(f"Embedding 调用失败: {exc}") from exc
            print(f"[embedding] fallback mock vectors: {exc}")
            return [_mock_vector(t, dim) for t in texts]


class MilvusStore:
    """对接 Desktop milvus-standalone 已有 collection：contract_review_knowledge。"""

    VECTOR_FIELD = "embedding"

    def __init__(self) -> None:
        self.settings = get_settings()
        self._client = None
        self.embedder = EmbeddingClient()

    @property
    def enabled(self) -> bool:
        return self.settings.vector_store == "milvus"

    @property
    def collection(self) -> str:
        return self.settings.milvus_collection

    def connect(self) -> bool:
        if not self.enabled:
            return False
        try:
            from pymilvus import MilvusClient

            uri = self.settings.milvus_address
            if not uri.startswith("http"):
                uri = f"http://{uri}"
            self._client = MilvusClient(uri=uri)
            # 轻量探活
            self._client.list_collections()
            return True
        except Exception as exc:
            print(f"[milvus] connect failed: {exc}")
            self._client = None
            return False

    def ensure_collection(self) -> bool:
        if not self.connect() or self._client is None:
            return False
        name = self.collection
        dim = int(self.settings.embedding_dim or 1024)
        if self._client.has_collection(name):
            return True
        try:
            from pymilvus import DataType, MilvusClient

            schema = MilvusClient.create_schema(auto_id=True, enable_dynamic_field=True)
            schema.add_field("id", DataType.INT64, is_primary=True, auto_id=True)
            schema.add_field("source_id", DataType.VARCHAR, max_length=512)
            schema.add_field("source_type", DataType.VARCHAR, max_length=64)
            schema.add_field("title", DataType.VARCHAR, max_length=512)
            schema.add_field("category", DataType.VARCHAR, max_length=256)
            schema.add_field("clause_id", DataType.VARCHAR, max_length=128)
            schema.add_field("source_name", DataType.VARCHAR, max_length=512)
            schema.add_field("source_url", DataType.VARCHAR, max_length=1024)
            schema.add_field("chunk_index", DataType.INT64)
            schema.add_field("content_hash", DataType.VARCHAR, max_length=128)
            schema.add_field("content", DataType.VARCHAR, max_length=4096)
            schema.add_field("law_status", DataType.VARCHAR, max_length=16)
            schema.add_field("superseded_by", DataType.VARCHAR, max_length=64)
            schema.add_field("effective_date", DataType.VARCHAR, max_length=32)
            schema.add_field(self.VECTOR_FIELD, DataType.FLOAT_VECTOR, dim=dim)
            index_params = self._client.prepare_index_params()
            index_params.add_index(field_name=self.VECTOR_FIELD, metric_type="COSINE", index_type="AUTOINDEX")
            self._client.create_collection(collection_name=name, schema=schema, index_params=index_params)
            return True
        except Exception as exc:
            print(f"[milvus] create collection failed: {exc}")
            return False

    def status(self) -> dict[str, Any]:
        ok = self.connect() if self.enabled else False
        count = 0
        if ok and self._client is not None:
            try:
                if self._client.has_collection(self.collection):
                    count = int(self._client.get_collection_stats(self.collection).get("row_count", 0))
            except Exception:
                count = 0
        return {
            "store": "milvus" if self.enabled else "local",
            "ready": ok if self.enabled else True,
            "collection": self.collection if self.enabled else None,
            "documents": count,
            "hasData": count > 0,
            "address": self.settings.milvus_address if self.enabled else None,
            "embeddingProvider": self.settings.embedding_provider,
            "embeddingModel": self.settings.embedding_model,
            "embeddingDim": self.settings.embedding_dim,
        }

    def _doc_to_row(self, doc: Any, vector: list[float]) -> dict[str, Any]:
        content = (getattr(doc, "content", None) or "")[:4000]
        return {
            "source_id": str(getattr(doc, "source_id", None) or getattr(doc, "id", "") or "")[:512],
            "source_type": str(getattr(doc, "source_type", None) or "law")[:64],
            "title": str(getattr(doc, "title", None) or "")[:512],
            "category": str(getattr(doc, "category", None) or "")[:256],
            "clause_id": str(getattr(doc, "clause_id", None) or "")[:128],
            "source_name": str(getattr(doc, "source_name", None) or "")[:512],
            "source_url": str(getattr(doc, "source_url", None) or "")[:1024],
            "chunk_index": int(getattr(doc, "chunk_index", None) or 0),
            "content_hash": str(getattr(doc, "content_hash", None) or "")[:128],
            "content": content,
            "law_status": str(getattr(doc, "law_status", None) or "现行")[:16],
            "superseded_by": "",
            "effective_date": "",
            self.VECTOR_FIELD: vector,
        }

    def upsert_documents(self, docs: list[Any], *, batch_size: int = 32) -> int:
        if not docs:
            return 0
        if not self.ensure_collection() or self._client is None:
            raise RuntimeError("Milvus 不可用")
        synced = 0
        for i in range(0, len(docs), batch_size):
            batch = docs[i : i + batch_size]
            texts = [getattr(d, "content", "") or "" for d in batch]
            vectors = self.embedder.embed(texts)
            # 按 content_hash 删除旧向量，避免重复
            for d in batch:
                h = getattr(d, "content_hash", None)
                if h:
                    try:
                        self._client.delete(collection_name=self.collection, filter=f'content_hash == "{h}"')
                    except Exception:
                        pass
            rows = [self._doc_to_row(d, v) for d, v in zip(batch, vectors)]
            self._client.insert(collection_name=self.collection, data=rows)
            synced += len(rows)
        return synced

    def search(self, queries: list[str], *, limit: int = 8, score_threshold: float = 0.0) -> list[dict[str, Any]]:
        if not queries:
            return []
        if not self.connect() or self._client is None:
            return []
        if not self._client.has_collection(self.collection):
            return []
        vectors = self.embedder.embed(queries)
        seen: set[str] = set()
        hits: list[dict[str, Any]] = []
        for vec in vectors:
            try:
                results = self._client.search(
                    collection_name=self.collection,
                    data=[vec],
                    limit=max(limit, 3),
                    output_fields=[
                        "source_id",
                        "source_type",
                        "title",
                        "category",
                        "clause_id",
                        "source_name",
                        "source_url",
                        "chunk_index",
                        "content_hash",
                        "content",
                        "law_status",
                    ],
                    search_params={"metric_type": "COSINE"},
                )
            except Exception as exc:
                print(f"[milvus] search failed: {exc}")
                continue
            for group in results or []:
                for item in group:
                    entity = item.get("entity") or item
                    score = float(item.get("distance") if item.get("distance") is not None else item.get("score") or 0)
                    # COSINE distance in MilvusClient often returns similarity already; normalize
                    if score > 1:
                        score = 1.0 / (1.0 + score)
                    if score < score_threshold:
                        continue
                    key = str(entity.get("content_hash") or entity.get("source_id") or entity.get("id") or "")
                    if key and key in seen:
                        continue
                    if key:
                        seen.add(key)
                    chunk_index = int(entity.get("chunk_index") or 0)
                    source_id = entity.get("source_id")
                    hits.append(
                        {
                            "id": entity.get("id") or item.get("id"),
                            "source_type": entity.get("source_type"),
                            "source_id": source_id,
                            "chunk_id": f"{source_id}:{chunk_index}" if source_id is not None else str(chunk_index),
                            "chunk_index": chunk_index,
                            "title": entity.get("title"),
                            "content": entity.get("content"),
                            "content_hash": entity.get("content_hash"),
                            "clause_id": entity.get("clause_id"),
                            "source_name": entity.get("source_name"),
                            "source_url": entity.get("source_url"),
                            "law_status": entity.get("law_status") or "现行",
                            "score": score,
                            "rerank_score": score,
                            "retrieval": "vector",
                            "rerank_applied": False,
                            "metadata": {"store": "milvus", "version": entity.get("law_status") or "现行"},
                        }
                    )
                    if len(hits) >= limit:
                        return hits
        hits.sort(key=lambda x: -float(x.get("score") or 0))
        return hits[:limit]

    def rebuild_from_documents(self, docs: list[Any], *, batch_size: int = 16) -> Iterator[dict[str, Any]]:
        total = len(docs)
        yield {"phase": "sync_start", "message": "开始重建 Milvus 索引", "current": 0, "total": total, "store": "milvus"}
        if not self.ensure_collection():
            yield {"phase": "error", "message": "Milvus 连接失败", "current": 0, "total": total}
            return
        synced = 0
        for i in range(0, total, batch_size):
            batch = docs[i : i + batch_size]
            try:
                synced += self.upsert_documents(batch, batch_size=len(batch))
            except Exception as exc:
                yield {"phase": "error", "message": str(exc), "current": synced, "total": total, "store": "milvus"}
                return
            yield {
                "phase": "sync_documents",
                "message": f"已同步 {synced}/{total}",
                "current": synced,
                "total": total,
                "store": "milvus",
            }
        yield {
            "phase": "complete",
            "message": "Milvus 知识索引重建完成",
            "synced": synced,
            "total": total,
            "store": "milvus",
            "current": synced,
        }


def get_vector_status() -> dict[str, Any]:
    settings = get_settings()
    if settings.vector_store == "milvus":
        return MilvusStore().status()
    return {
        "store": "local",
        "ready": True,
        "collection": None,
        "documents": 0,
        "hasData": False,
        "address": None,
        "embeddingProvider": settings.embedding_provider,
        "embeddingModel": settings.embedding_model,
        "embeddingDim": settings.embedding_dim,
    }


