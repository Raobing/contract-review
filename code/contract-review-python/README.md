# 智能合同审批系统

> 企业级 AI 合同审批系统：后端为 **FastAPI + LangChain + LangGraph（仅审查 AI 子图）**，前端为项目内 Vue3 管理端。

- AI 层细节：[AI_CORE_ARCHITECTURE.md](./AI_CORE_ARCHITECTURE.md)
- 修复进度：[PYTHON_REFACTOR_FIX_PLAN.md](./PYTHON_REFACTOR_FIX_PLAN.md)

## 技术栈

| 层级 | 选型 |
| --- | --- |
| 前端 | Vue3 + Vite + Element Plus + OnlyOffice |
| API | FastAPI + Uvicorn + python-socketio |
| AI 编排 | LangGraph：`retrieve → llm_review → validate_citations` |
| LLM | LangChain / langchain-openai（`app/services/llm/chat.py`） |
| Embedding | BGE-M3 独立服务（OpenAI-compatible `/v1/embeddings`） |
| Rerank | 本机 `bge-reranker-large`；云端可 `BAAI/bge-reranker-v2-m3` |
| 向量库 | Milvus（`VECTOR_STORE=milvus`）或本地关键词回退 |
| 异步 | 线程 + `analysis_jobs`；生产可开 Celery + Redis |
| 业务库 | SQLAlchemy 2 + PostgreSQL + Alembic |
| 内控 | 状态机 + 风险门禁 + 审批流 + 写操作审计 |

## 目录

```text
contract-review-python/
  backend/                    # FastAPI
    app/
    alembic/
    scripts/                  # smoke / BGE 服务 / 验收脚本
    .env.example
    requirements.txt
  frontend/                   # Vue3 前端源码与静态产物
  docker-compose.yml          # 仅可选 backend/frontend；禁止再起 postgres/redis
  .env.production.example
  AI_CORE_ARCHITECTURE.md
  PYTHON_REFACTOR_FIX_PLAN.md
  README.md
```

---

## 所需环境

| 项 | 要求 |
| --- | --- |
| Python | ≥ 3.11（推荐用 `backend/.venv`） |
| Docker Desktop | 复用已有 PG / Redis / Milvus / OnlyOffice |
| NVIDIA CUDA（可选） | 本机 BGE 加速；已在 RTX 5070 验收过 |
| 磁盘 | 本机 BGE 权重约 4GB+（m3 + reranker） |

### 1. 基础设施（必须复用 Desktop，勿重复起库）

```bash
docker ps -a --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}"
```

| 服务 | 示例容器 | 端口 | 说明 |
| --- | --- | --- | --- |
| PostgreSQL | `postgres-standalone` | `5432` | 库名常用 `contract_review` |
| Redis | `redis` | `6379` | Celery 可选；默认 `USE_CELERY=false` |
| Milvus | `milvus-standalone` | `19530` | 真向量时需要 |
| OnlyOffice | `onlyoffice-standalone` | `8088` | 在线编辑；无则可跳过 |

**禁止**再对本项目 `docker compose` 起第二套 postgres/redis（易端口冲突）。

### 2. 本机 BGE 权重（已有路径）

```text
D:\AI02-就业\B-大模型项目\2-rag项目\models\bge-m3
D:\AI02-就业\B-大模型项目\2-rag项目\models\bge-reranker-large
```

加载方式：独立进程 `scripts/serve_local_bge.py`（默认 CUDA），**不要**塞进 FastAPI 主进程。

### 3. 解释器依赖

| 用途 | 解释器 |
| --- | --- |
| 后端 API | `backend\.venv`（`pip install -r requirements.txt`） |
| 本地 BGE 服务 | 优先 VLM 项目已装 torch 的 venv（`start_local_bge.ps1` 自动选用） |

---

## 环境变量

### 复制模板

```bash
cd backend
copy .env.example .env
# 生产密钥模板（仓库根目录）：
# copy ..\.env.production.example ..\.env.production
```

前端配置（若使用本目录 `frontend`）：

```bash
cd frontend
# VITE_APP_BACKEND_API_URL=http://127.0.0.1:3000
# VITE_APP_ONLYOFFICE_URL=http://localhost:8088/
```

### 后端 `backend/.env` 推荐（本机联调）

```env
APP_ENV=development
AUTO_CREATE_SCHEMA=true
JWT_AUTH_ENABLED=false
CORS_ORIGINS=*

PORT=3000
JWT_SECRET=dev-local-jwt-secret-change-before-prod
DATABASE_URL=postgresql://postgres:1234@127.0.0.1:5432/contract_review

LLM_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
LLM_API_KEY=
LLM_MODEL=qwen-plus

# 本地 BGE :8001（先 start_local_bge.ps1）
EMBEDDING_PROVIDER=bge-service
EMBEDDING_BASE_URL=http://127.0.0.1:8001/v1
EMBEDDING_API_KEY=local-bge-key
EMBEDDING_MODEL=bge-m3
EMBEDDING_DIM=1024
RERANK_BASE_URL=http://127.0.0.1:8001/v1
RERANK_API_KEY=local-bge-key
RERANK_MODEL=bge-reranker-large

VECTOR_STORE=milvus
MILVUS_ADDRESS=127.0.0.1:19530
MILVUS_COLLECTION=contract_review_knowledge

ONLYOFFICE_URL=http://localhost:8088
ONLYOFFICE_JWT_SECRET=change-me-onlyoffice-jwt-secret
APP_HOST=http://localhost:3000
STORAGE_PROVIDER=local
USE_CELERY=false
```

### 关键变量说明

| 变量 | 说明 |
| --- | --- |
| `APP_ENV` | `development` / `production`；生产强制 JWT、禁弱口令、默启验证码 |
| `JWT_AUTH_ENABLED` | 开发可 false；生产恒 true |
| `DATABASE_URL` | PostgreSQL（补齐业务字段 既有库） |
| `LLM_*` | 审查 / 问答；开发无 Key 可 mock |
| `EMBEDDING_*` | BGE 服务；无服务时 keyword_fallback |
| `VECTOR_STORE` | `milvus` 或 `local` |
| `ONLYOFFICE_*` / `APP_HOST` | 在线编辑与回调 |
| `AUTO_CREATE_SCHEMA` | 开发可 true；生产 false，只走 Alembic |
| `BOOTSTRAP_ADMIN_PASSWORD` | 生产首次接管 admin 口令（可选） |
| `LOGIN_CAPTCHA_ENABLED` | 生产默认开算术验证码 |

完整注释见 `backend/.env.example`。

### 开发 / 生产差异

| 项 | 开发 | 生产 |
| --- | --- | --- |
| `APP_ENV` | `development` | `production` |
| JWT | 可关；可用 `X-User-ID` | 强制 JWT |
| CORS | `*` | 显式白名单 |
| Schema | 可自动建表 | 仅 Alembic |
| LLM mock | 允许 | 禁止 |
| Embedding | 可起 `:8001`；否则回退关键词 | 必须可调通 BGE +（建议）Milvus |

---

## 启动方式

### 方式 A：本机完整联调（推荐）

按顺序开 **3～4 个终端**（同一时间 其他后端服务不要占 `:3000`）。

**① 基础设施**  
确认 Docker Desktop 中 PG /（可选）Milvus / OnlyOffice 已 Running。

**② 本地 BGE（真向量时需要，CUDA）**

```powershell
cd backend
powershell -ExecutionPolicy Bypass -File scripts\start_local_bge.ps1
# 默认 BGE_DEVICE=cuda，监听 http://127.0.0.1:8001
# 健康检查：GET http://127.0.0.1:8001/health
```

**③ 后端 API**

```powershell
cd backend
.\.venv\Scripts\activate
# 首次：
# python -m venv .venv
# pip install -r requirements.txt
# copy .env.example .env
# 填好 LLM_API_KEY / DATABASE_URL / Embedding 等

alembic upgrade head
# 当前 head 示例：e5f6a7b8c9d0

uvicorn app.main:socket_app --host 127.0.0.1 --port 3000
```

探针：

- 健康：`http://127.0.0.1:3000/api/system/health`
- 存活：`/api/system/liveness`
- 就绪：`/api/system/readiness`
- 迁移：`/api/system/migrations/status`

**④ 前端**

```powershell
docker compose up -d frontend
```

浏览器：`http://localhost:8080`。

### 方式 B：仅 API 冒烟（不启前端 / 可不启 BGE）

```powershell
cd backend
.\.venv\Scripts\activate
uvicorn app.main:socket_app --host 127.0.0.1 --port 3000
# 另开终端：
python scripts\smoke_api.py
python scripts\smoke_deep_flow.py
```

无 BGE 时 `check_embedding_milvus.py` 会报 `keyword_fallback`（非失败）。

### 方式 C：生产配置冒烟（独立端口）

```powershell
cd backend
powershell -ExecutionPolicy Bypass -File scripts\start_prod_smoke_server.ps1
# 默认 :3001，强 secret + captcha + BOOTSTRAP
# 另开终端：
python scripts\smoke_prod_api.py http://127.0.0.1:3001
```

### 方式 D：真向量验收

先保证 ② BGE `:8001` 与 Milvus 已起，且 `.env` 中 `VECTOR_STORE=milvus`、`EMBEDDING_API_KEY=local-bge-key`。

```powershell
cd backend
python scripts\check_embedding_milvus.py
# 期望：mode=vector，searchHits>0，ok=true
```

### 启动顺序小结

```text
Docker(PG/Milvus/OO) → BGE:8001 → uvicorn:3000 → frontend:8080
```

---

## 自测

```bash
cd backend
pytest -q
# 基线约 61 passed

python scripts/smoke_api.py
python scripts/smoke_deep_flow.py
python scripts/check_embedding_milvus.py
# python scripts/smoke_prod_api.py http://127.0.0.1:3001
```

## 架构边界

- LangGraph **只**管 AI 审查子图，不管上传 / 落库 / 审批
- LLM 统一走 LangChain；BGE **独立服务**，权重不进 API 进程
- 状态机 / 风险门禁 / 审批为纯业务代码
- 生产禁止静默 LLM/Embedding mock；开发可明确回退
- 写操作由审计中间件写入 `audit_logs`

---

## 端口约定

- 后端：`3000`
- 前端：`8080`
- BGE 服务：`8001`
- Milvus：`19530`
- PostgreSQL：`5432`

