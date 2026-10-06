# 后端大模型核心技术架构

| 层级 | 企业级选型 | 技术应用 |
| --- | --- | --- |
| AI 业务入口 | FastAPI | 合同预分析、正式审查、专项审查、智能问答、知识库检索 |
| 审查任务 | Celery + Redis / DB Worker | 异步执行审查，记录状态、进度、错误、结果；生产优先 Celery + Redis；**当前默认仍为线程 + `analysis_jobs` DB 状态** |
| 流程编排 | LangGraph | 编排 `retrieve -> llm_review -> validate_citations` 审查子图 |
| LLM 调用 | LangChain / langchain-openai | 统一 ChatModel 调用入口（`app/services/llm/chat.py`），兼容 Qwen、DeepSeek、GPT 等 OpenAI-compatible 模型 |
| Prompt 管理 | ChatPromptTemplate（目标） | 当前 `call_json_llm` 已走 LangChain `ChatOpenAI`；**PromptTemplate / JsonOutputParser 版本化仍待补齐** |
| 输出解析 | JSON 解析 + llm_call_logs | 约束 LLM 输出为结构化 JSON，便于风险、建议、依据落库 |
| 向量化模型 | BGE-M3 | 默认服务模型名 `BAAI/bge-m3`；**本机权重**见下方「本地模型」 |
| 向量服务 | 独立进程 / Xinference / vLLM / TEI | 企业主流独立推理服务，暴露 OpenAI-compatible `/v1/embeddings`；本地用 `scripts/serve_local_bge.py` |
| 向量库 | Milvus | 存储知识库向量，执行相似度召回（`VECTOR_STORE=milvus`） |
| Rerank | BGE Reranker | 云端默认 `BAAI/bge-reranker-v2-m3`；**本机权重为 `bge-reranker-large`**；客户端统一接入仍待加深 |
| RAG 管线 | BGE Embedding + Milvus +（预留）Rerank | 检索法规、案例、标准条款，增强合同审查依据；无 Embedding 时 keyword_fallback |
| 调用审计 | llm_call_logs | 记录模型、耗时、token、错误、request_id、tenant_id |
| 可观测性 | OpenTelemetry + Prometheus（规划） | 采集调用链路、耗时、失败率、token、召回命中率 |
| 生产策略 | 禁止静默 mock | 生产环境缺 LLM/BGE 配置时明确失败，开发环境允许回退 |

## 本地模型（本仓库对接路径）

本机已下载权重（勿拷进 FastAPI 进程）：

```text
D:\AI02-就业\B-大模型项目\2-rag项目\models\
  bge-m3\                 # Embedding（约 2.2GB pytorch_model.bin）
  bge-reranker-large\     # Rerank（CrossEncoder / FlagReranker）
```

启动本地 OpenAI-compatible 服务：

```powershell
cd backend
powershell -ExecutionPolicy Bypass -File scripts\start_local_bge.ps1
# 默认 http://127.0.0.1:8001/v1/embeddings 与 /v1/rerank
```

合同审批后端 `.env`：

```env
EMBEDDING_PROVIDER=bge-service
EMBEDDING_BASE_URL=http://127.0.0.1:8001/v1
EMBEDDING_API_KEY=local-bge-key
EMBEDDING_MODEL=bge-m3
EMBEDDING_DIM=1024
RERANK_BASE_URL=http://127.0.0.1:8001/v1
RERANK_API_KEY=local-bge-key
RERANK_MODEL=bge-reranker-large
VECTOR_STORE=milvus
```

验收：`python scripts/check_embedding_milvus.py` 期望 `mode=vector`。

## 标准调用链

```text
合同文本 / 用户问题
  -> BGE-M3 Embedding（独立服务 :8001）
  -> Milvus 召回候选依据
  -> BGE Reranker 重排（本地 large / 云端 v2-m3；客户端待加深）
  -> LangChain ChatModel 调用 LLM
  -> JSON 解析
  -> LangGraph validate_citations
  -> 保存审查结果 / 风险项 / 调用日志
```

## 配置基线（云端 / Xinference 示例）

```env
LLM_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
LLM_MODEL=qwen-plus
LLM_API_KEY=...

EMBEDDING_PROVIDER=bge-service
EMBEDDING_BASE_URL=http://localhost:8001/v1
EMBEDDING_API_KEY=local-bge-key
EMBEDDING_MODEL=BAAI/bge-m3
EMBEDDING_DIM=1024

RERANK_PROVIDER=bge-reranker
RERANK_BASE_URL=http://localhost:8001/v1
RERANK_API_KEY=local-bge-key
RERANK_MODEL=BAAI/bge-reranker-v2-m3

VECTOR_STORE=milvus
MILVUS_ADDRESS=localhost:19530
MILVUS_COLLECTION=contract_review_knowledge
```

## 架构原则

- LLM 调用统一走 LangChain，不在业务路由中直接调用模型 SDK。
- BGE 模型必须独立服务化部署，不与 FastAPI 主进程混跑；本地优先 `serve_local_bge.py`，生产优先 Xinference / vLLM / TEI。
- LangGraph 只编排 AI 审查子图，不接管业务状态机、审批和风控决策。
- RAG 结果应带 `source_id`、`chunk_id`、版本、命中分数；rerank 分数字段已预留。
- 生产环境禁止无声 mock，开发环境允许明确标记的回退模式。

## 企业主流约束

- API 层：FastAPI + Uvicorn/Gunicorn，统一异常、鉴权、审计、限流。
- 任务层：生产优先 Celery + Redis；本地/低并发可保留 DB Worker 兼容模式。
- LLM 层：应用侧统一 LangChain；模型服务侧统一 OpenAI-compatible API。
- Embedding 层：BGE-M3 独立推理服务；本机权重目录见上，不在 API 进程内 `SentenceTransformer(...)`。
- RAG 层：Milvus 向量检索 + BGE Reranker 二阶段排序（服务已可起，业务客户端加深中）。
- 数据层：PostgreSQL + Alembic（当前 head：`e5f6a7b8c9d0`）；生产禁止自动改表。
- 观测层：OpenTelemetry Trace + Prometheus Metrics + 结构化日志（规划项）。
