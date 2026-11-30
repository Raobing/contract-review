"""BGE Rerank 客户端。服务不可用时返回 None，由调用方保留融合分。"""

from __future__ import annotations

import httpx

from app.config import get_settings


class RerankClient:
    def __init__(self) -> None:
        self.settings = get_settings()

    @property
    def enabled(self) -> bool:
        base = (self.settings.rerank_base_url or "").strip()
        key = (self.settings.rerank_api_key or self.settings.embedding_api_key or "").strip()
        return bool(base and key)

    def score(self, query: str, documents: list[str]) -> list[float] | None:
        """返回与 documents 等长的相关性分数。失败时返回 None。"""
        if not documents:
            return []
        if not self.enabled or not (query or "").strip():
            return None
        base = self.settings.rerank_base_url.rstrip("/")
        url = f"{base}/rerank"
        key = self.settings.rerank_api_key or self.settings.embedding_api_key
        timeout = float(self.settings.rerank_timeout_sec or 20)
        try:
            response = httpx.post(
                url,
                headers={"Authorization": f"Bearer {key}"},
                json={
                    "model": self.settings.rerank_model,
                    "query": query,
                    "documents": documents,
                    "top_n": len(documents),
                },
                timeout=timeout,
            )
            response.raise_for_status()
            payload = response.json()
        except Exception as exc:
            print(f"[rerank] fallback to fusion score: {exc}")
            return None

        scores = [0.0] * len(documents)
        rows = payload.get("results") or payload.get("data") or []
        seen = False
        for item in rows:
            if not isinstance(item, dict) or "index" not in item:
                continue
            index = int(item["index"])
            if index < 0 or index >= len(scores):
                continue
            raw = item.get("relevance_score")
            if raw is None:
                raw = item.get("score")
            scores[index] = float(raw or 0)
            seen = True
        if not seen:
            return None
        return scores
