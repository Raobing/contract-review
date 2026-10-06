#!/usr/bin/env python
"""本地 BGE OpenAI-compatible Embedding 服务（独立进程，不嵌入 FastAPI）。

默认模型目录（本机已有权重）:
  D:\\AI02-就业\\B-大模型项目\\2-rag项目\\models\\bge-m3
  D:\\AI02-就业\\B-大模型项目\\2-rag项目\\models\\bge-reranker-large

推荐用带 torch/sentence-transformers 的解释器启动，例如 VLM 项目 venv:
  & \"D:\\AI02-就业\\B-大模型项目\\2-rag项目\\vlm-rag项目\\localGPT-Vision-main\\.venv\\Scripts\\python.exe\" `
    scripts\\serve_local_bge.py

合同审批后端 .env:
  EMBEDDING_PROVIDER=bge-service
  EMBEDDING_BASE_URL=http://127.0.0.1:8001/v1
  EMBEDDING_API_KEY=local-bge-key
  EMBEDDING_MODEL=bge-m3
  EMBEDDING_DIM=1024
  VECTOR_STORE=milvus
"""

from __future__ import annotations

import argparse
import json
import os
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

DEFAULT_MODELS_ROOT = Path(r"D:\AI02-就业\B-大模型项目\2-rag项目\models")
_MODEL = None
_MODEL_PATH: Path | None = None
_RERANKER = None
_RERANK_PATH: Path | None = None


def _load_embedder(model_path: Path):
    global _MODEL, _MODEL_PATH
    if _MODEL is not None and _MODEL_PATH == model_path:
        return _MODEL
    from sentence_transformers import SentenceTransformer

    want = (os.environ.get("BGE_DEVICE") or "cpu").strip().lower()
    print(f"[bge] loading embedding model from {model_path} (want={want})", flush=True)
    # 先 CPU 落盘加载，再迁到 CUDA，避免部分新卡在构造时直接 device=cuda 卡住
    _MODEL = SentenceTransformer(str(model_path), device="cpu", trust_remote_code=True)
    print("[bge] cpu weights loaded", flush=True)
    if want.startswith("cuda"):
        import torch

        if not torch.cuda.is_available():
            print("[bge] CUDA unavailable, stay on cpu", flush=True)
        else:
            print(f"[bge] moving to {want} ({torch.cuda.get_device_name(0)}) ...", flush=True)
            _MODEL = _MODEL.to(want)
            print("[bge] cuda ready", flush=True)
    _MODEL_PATH = model_path
    print("[bge] embedding model ready", flush=True)
    return _MODEL


def _load_reranker(model_path: Path):
    global _RERANKER, _RERANK_PATH
    if _RERANKER is not None and _RERANK_PATH == model_path:
        return _RERANKER
    try:
        from FlagEmbedding import FlagReranker

        print(f"[bge] loading FlagReranker from {model_path} ...")
        _RERANKER = FlagReranker(str(model_path), use_fp16=False)
    except Exception:
        from sentence_transformers import CrossEncoder

        print(f"[bge] FlagEmbedding unavailable, using CrossEncoder from {model_path} ...")
        _RERANKER = CrossEncoder(str(model_path), device=os.environ.get("BGE_DEVICE", "cpu"))
    _RERANK_PATH = model_path
    print("[bge] reranker ready")
    return _RERANKER


def _json_response(handler: BaseHTTPRequestHandler, status: int, payload: dict):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Access-Control-Allow-Origin", "*")
    handler.end_headers()
    handler.wfile.write(body)


class Handler(BaseHTTPRequestHandler):
    embed_model_path: Path = DEFAULT_MODELS_ROOT / "bge-m3"
    rerank_model_path: Path = DEFAULT_MODELS_ROOT / "bge-reranker-large"
    api_key: str = "local-bge-key"
    enable_rerank: bool = True

    def log_message(self, fmt: str, *args) -> None:
        print(f"[bge-http] {self.address_string()} {fmt % args}")

    def _auth_ok(self) -> bool:
        expected = (self.api_key or "").strip()
        if not expected:
            return True
        auth = self.headers.get("Authorization") or ""
        if auth == f"Bearer {expected}" or auth == expected:
            return True
        # 兼容无鉴权本地联调
        return expected in {"local-bge-key", "none", "-"}

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers()

    def do_GET(self):
        path = urlparse(self.path).path
        if path in {"/", "/health", "/v1/health"}:
            _json_response(
                self,
                200,
                {
                    "status": "ok",
                    "embedding_model": str(self.embed_model_path),
                    "rerank_model": str(self.rerank_model_path) if self.enable_rerank else None,
                },
            )
            return
        _json_response(self, 404, {"error": {"message": "not found", "type": "not_found"}})

    def do_POST(self):
        if not self._auth_ok():
            _json_response(self, 401, {"error": {"message": "invalid api key", "type": "auth_error"}})
            return
        path = urlparse(self.path).path
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            _json_response(self, 400, {"error": {"message": "invalid json", "type": "invalid_request"}})
            return

        try:
            if path in {"/v1/embeddings", "/embeddings"}:
                self._embeddings(payload)
                return
            if path in {"/v1/rerank", "/rerank", "/v1/score"} and self.enable_rerank:
                self._rerank(payload)
                return
            _json_response(self, 404, {"error": {"message": f"unknown path {path}", "type": "not_found"}})
        except Exception as exc:
            traceback.print_exc()
            _json_response(self, 500, {"error": {"message": str(exc), "type": "server_error"}})

    def _embeddings(self, payload: dict):
        texts = payload.get("input")
        if isinstance(texts, str):
            texts = [texts]
        if not isinstance(texts, list) or not texts:
            _json_response(self, 400, {"error": {"message": "input required", "type": "invalid_request"}})
            return
        model = _load_embedder(self.embed_model_path)
        vectors = model.encode(list(texts), normalize_embeddings=True, show_progress_bar=False)
        data = []
        for i, vec in enumerate(vectors):
            arr = vec.tolist() if hasattr(vec, "tolist") else list(vec)
            data.append({"object": "embedding", "index": i, "embedding": arr})
        _json_response(
            self,
            200,
            {
                "object": "list",
                "data": data,
                "model": payload.get("model") or self.embed_model_path.name,
                "usage": {"prompt_tokens": 0, "total_tokens": 0},
            },
        )

    def _rerank(self, payload: dict):
        query = payload.get("query") or ""
        documents = payload.get("documents") or payload.get("texts") or []
        if not query or not isinstance(documents, list):
            _json_response(self, 400, {"error": {"message": "query and documents required", "type": "invalid_request"}})
            return
        top_n = int(payload.get("top_n") or len(documents))
        reranker = _load_reranker(self.rerank_model_path)
        pairs = [[query, str(d)] for d in documents]
        if hasattr(reranker, "compute_score"):
            scores = reranker.compute_score(pairs)
            if isinstance(scores, (int, float)):
                scores = [float(scores)]
            else:
                scores = [float(x) for x in scores]
        else:
            scores = [float(x) for x in reranker.predict(pairs)]
        ranked = sorted(
            [{"index": i, "relevance_score": scores[i], "document": documents[i]} for i in range(len(documents))],
            key=lambda x: x["relevance_score"],
            reverse=True,
        )[:top_n]
        _json_response(self, 200, {"model": self.rerank_model_path.name, "results": ranked})


def main() -> int:
    parser = argparse.ArgumentParser(description="Local BGE OpenAI-compatible server")
    parser.add_argument("--host", default=os.environ.get("BGE_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("BGE_PORT", "8001")))
    parser.add_argument(
        "--models-root",
        default=os.environ.get("BGE_MODELS_ROOT", str(DEFAULT_MODELS_ROOT)),
        help="models 根目录，内含 bge-m3 / bge-reranker-large",
    )
    parser.add_argument("--embed-model", default=os.environ.get("BGE_EMBED_MODEL", "bge-m3"))
    parser.add_argument("--rerank-model", default=os.environ.get("BGE_RERANK_MODEL", "bge-reranker-large"))
    parser.add_argument("--api-key", default=os.environ.get("BGE_API_KEY", "local-bge-key"))
    parser.add_argument("--no-rerank", action="store_true")
    parser.add_argument("--preload", action="store_true", help="启动时预加载 embedding 模型")
    args = parser.parse_args()

    root = Path(args.models_root)
    embed_path = root / args.embed_model if not Path(args.embed_model).is_absolute() else Path(args.embed_model)
    rerank_path = root / args.rerank_model if not Path(args.rerank_model).is_absolute() else Path(args.rerank_model)
    if not embed_path.exists():
        raise SystemExit(f"embedding model not found: {embed_path}")

    Handler.embed_model_path = embed_path
    Handler.rerank_model_path = rerank_path
    Handler.api_key = args.api_key
    Handler.enable_rerank = (not args.no_rerank) and rerank_path.exists()

    if args.preload:
        _load_embedder(embed_path)

    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"[bge] serving on http://{args.host}:{args.port}")
    print(f"[bge] POST /v1/embeddings  model={embed_path}")
    if Handler.enable_rerank:
        print(f"[bge] POST /v1/rerank      model={rerank_path}")
    print(f"[bge] api_key={args.api_key}")
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
