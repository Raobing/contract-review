# Contract Review AI（Node 版）

> 基于 AI 的中文合同审查与知识库增强平台：合同风险分析、OnlyOffice 在线审阅、法律知识检索与智能问答。  
> 本仓库为 **Node.js + Express** 实现；同业务的 Python 重构版见旁路目录 `../contract-review-python`。

如需帮助，可微信联系：

<img width="300" height="100" alt="wx" src="https://github.com/user-attachments/assets/fe7f2d59-5032-4ab5-a7d7-82bffcec1041" />

## Features

- 合同上传与 AI 预分析（DOCX / PDF，异步任务 + Socket.IO 进度）
- 合同风险审查（风险点、建议、法条引用、专项审查、报告导出）
- OnlyOffice 在线协同编辑与版本对比
- 法律知识库（法规 / 裁判文书 / 标准条款 + Milvus 向量检索）
- 企业核验、审查模板、智能问答（SSE）
- Embedding / Rerank / 双通道检索、谈判博弈模拟、印章视觉分析（可选）

---

## Demo

| 首页 | 合同分析 |
| --- | --- |
| ![](img/1.jpg) | ![](img/2.jpg) |

| 风险审查 | 修改建议 |
| --- | --- |
| ![](img/3.jpg) | ![](img/5.jpg) |

| 知识库 | 智能问答 |
| --- | --- |
| ![](img/10.jpg) | ![](img/9.jpg) |

更多演示图：

![](img/7.jpg)

![](img/12.jpg)

![](img/6.jpg)

![](img/4.jpg)

![](img/11.jpg)

---

## 技术栈

| 层级 | 选型 |
| --- | --- |
| 前端 | Vue 3 + Vite + Element Plus + Tailwind + OnlyOffice |
| 后端 | Node.js（≥20）+ Express + Knex + Socket.IO |
| 业务库 | PostgreSQL |
| 向量 | Milvus + Embedding / Rerank（OpenAI Compatible） |
| 文档 | OnlyOffice Document Server |
| 对象存储 | 本地目录或 MinIO（可选） |
| 部署 | Docker Compose（完整栈）或本机复用 Desktop 已有容器 |

---

## 目录结构

```text
contract-review-node/
├── backend/                 # Express API
│   ├── data/                # 法律法规、裁判文书、模板
│   ├── routes/
│   ├── services/
│   ├── .env.example
│   └── uploads/
├── frontend/                # Vue 前端
│   ├── .env.example
│   └── .env.development
├── img/                     # README Demo 截图
├── data/                    # Compose 持久化目录（postgres/milvus/onlyoffice）
├── docker-compose.yml
└── README.md
```

---

## 环境要求

| 项 | 建议 |
| --- | --- |
| Node.js | ≥ 20，npm ≥ 10 |
| Docker Desktop | 用于 PostgreSQL / Milvus / OnlyOffice（推荐复用已有容器） |
| 可选 Embedding | 本机 BGE 服务，或云端 Embedding API |

### 本机推荐：复用 Docker Desktop 已有服务

**不要再额外 `docker compose` 起一套 postgres/redis**，先检查：

```bash
docker ps -a --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}"
```

常见已启动容器与端口：

| 服务 | 示例容器名 | 端口 |
| --- | --- | --- |
| PostgreSQL | `postgres-standalone` | `5432` |
| Redis | `redis` | `6379`（本后端非强依赖） |
| Milvus | `milvus-standalone` | `19530` |
| OnlyOffice | `onlyoffice-standalone` | `8088`（以本机实际为准） |

库名示例：`contract_review`（与 Python 版可共用同一 PG）。

---

## 环境变量

### 1. 复制模板

```bash
# backend
cd backend
copy .env.example .env

# frontend（开发用 .env.development；也可 copy .env.example）
cd ../frontend
copy .env.example .env.development
```

### 2. 后端 `backend/.env`（本机联调常用）

```env
PORT=3000

# 开发可 false（兼容 X-User-ID）；生产必须 true + 强 JWT_SECRET
JWT_AUTH_ENABLED=false
JWT_SECRET=dev-local-jwt-secret-change-before-prod
JWT_EXPIRES_IN=30m

# LLM（OpenAI Compatible，如通义）
LLM_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
LLM_API_KEY=
LLM_MODEL=qwen-plus
LLM_TIMEOUT_MS=90000

# Embedding（云端或本机 BGE OpenAI-compatible 服务）
EMBEDDING_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
EMBEDDING_API_KEY=
EMBEDDING_MODEL=text-embedding-v4
EMBEDDING_DIM=1024

# 可选 Rerank
RERANK_BASE_URL=
RERANK_API_KEY=
RERANK_MODEL=

# 复用 Desktop PostgreSQL（按本机账号修改）
DATABASE_URL=postgres://postgres:1234@127.0.0.1:5432/contract_review

VECTOR_STORE=milvus
MILVUS_ADDRESS=127.0.0.1:19530
MILVUS_COLLECTION=contract_review_knowledge

ONLYOFFICE_URL=http://localhost:8088
ONLYOFFICE_JWT_SECRET=change-me-onlyoffice-jwt-secret
APP_HOST=http://localhost:3000
BACKEND_URL_FOR_DOCKER=http://host.docker.internal:3000

# 开发可 local；生产建议 minio
STORAGE_PROVIDER=local
```

**必填（否则主链路会退化或失败）：**

- `LLM_API_KEY`（审查 / 问答）
- `EMBEDDING_API_KEY`（真向量；无 Key 时开发可走 mock embedding）
- `DATABASE_URL`
- `ONLYOFFICE_JWT_SECRET`（与 Document Server 一致）

**本机 BGE（与 Python 版同一套权重，可选）：**

```text
D:\AI02-就业\B-大模型项目\2-rag项目\models\bge-m3
```

若已用 Python 版 `serve_local_bge.py` 起了 `:8001`，Node 可改为：

```env
EMBEDDING_BASE_URL=http://127.0.0.1:8001/v1
EMBEDDING_API_KEY=local-bge-key
EMBEDDING_MODEL=bge-m3
EMBEDDING_DIM=1024
VECTOR_STORE=milvus
```

### 3. 前端 `frontend/.env.development`

```env
VITE_APP_BACKEND_API_URL=http://localhost:3000
VITE_APP_ONLYOFFICE_URL=http://localhost:8088/
```

说明：`VITE_APP_BACKEND_API_URL` **不要**带 `/api`；前端 `api.js` 会自动拼接。

### 4. 变量一览

| 变量 | 说明 |
| --- | --- |
| `PORT` | 后端端口，默认 3000 |
| `JWT_AUTH_ENABLED` | 是否强制 JWT |
| `LLM_*` | 聊天模型 |
| `EMBEDDING_*` / `RERANK_*` | 向量化 / 重排 |
| `DATABASE_URL` | PostgreSQL |
| `VECTOR_STORE` / `MILVUS_*` | 向量库 |
| `ONLYOFFICE_URL` / `ONLYOFFICE_JWT_SECRET` | 文档服务 |
| `APP_HOST` | 后端对外地址（给 OnlyOffice 回调等） |
| `STORAGE_PROVIDER` / `MINIO_*` | 对象存储 |
| `KNOWLEDGE_SEED_*` / `LAW_SEED_*` / `CASE_SEED_*` | 知识库种子 |
| `VITE_APP_BACKEND_API_URL` | 前端访问的后端根地址 |
| `VITE_APP_ONLYOFFICE_URL` | 浏览器可打开的 OnlyOffice 地址 |

完整注释见 `backend/.env.example`。

---

## 启动方式

### 方式 A：本机开发（推荐教学 / 联调）

1. **确认基础设施已起**（PG / Milvus / OnlyOffice）
2. **配置** `backend/.env`、`frontend/.env.development`
3. **安装依赖**

```bash
cd backend
npm install

cd ../frontend
npm install
```

4. **启动后端**

```bash
cd backend
npm run dev
# 等价：nodemon index.js
# 生产态：npm start  → node index.js
```

首次启动会做库表兼容检查 / 初始化（Knex）。常用迁移命令：

```bash
npm run migrate
npm run migrate:status
```

健康检查：`http://127.0.0.1:3000/api/system/health`（以实际路由为准）。

5. **启动前端**

```bash
cd frontend
npm run dev
```

默认页面：

```text
http://localhost:8080
```

### 方式 B：Docker Compose 全栈

适用于希望一键起 postgres + milvus + minio + onlyoffice + backend/frontend 的场景：

```bash
# 在合同审批系统根目录准备好根级 .env（JWT / LLM Key 等）
docker compose up -d --build
```

注意：若本机 **已有** `postgres-standalone` / `milvus-standalone`，再 `compose up` 可能端口冲突。教学环境优先 **方式 A**。

### 方式 C：与 Python 版对照

| 项 | Node 本仓库 | Python 旁路 |
| --- | --- | --- |
| 后端入口 | `npm run dev` → `:3000` | `uvicorn app.main:socket_app` → `:3000` |
| 前端 | 本目录 `frontend` | 通常复用同一套 Vue |
| 数据库 | 可共用 `contract_review` | 同左 |
| Embedding | 云端或本机 `:8001` BGE | 同左（`scripts/start_local_bge.ps1`） |

**同一时间只起一个后端占 `:3000`**，避免抢端口。

---

## 知识库初始化

默认（见 `.env.example`）：

```env
KNOWLEDGE_SEED_TYPES=law,case
LAW_SEED_DIRS=
CASE_SEED_DIR=data/candidate_55192
CASE_SEED_LIMIT=
```

| 目标 | 配置 |
| --- | --- |
| 仅法规 | `KNOWLEDGE_SEED_TYPES=law` |
| 仅案例 | `KNOWLEDGE_SEED_TYPES=case` |
| 指定法规子目录 | `LAW_SEED_DIRS=经济法,行政法` |
| 强制重灌 | `FORCE_RESEED_LAWS=true` / `FORCE_RESEED_CASES=true` |

完整法规数据可另拉：

```bash
git clone https://github.com/xiaodingfeng/contract-review-laws.git
```

示例合同：`offer-demo.docx`（若仓库内提供）。

---

## 构建与检查

```bash
# 前端生产构建
cd frontend
npm run build

# 后端语法 + 单测
cd ../backend
npm run check
npm run check:prod
```

前端构建：Vite ESM、路由懒加载、手动分包。

可选 E2E：

```bash
cd frontend
npm run test:e2e:install
npm run test:e2e
```

---

## 安全注意

- 不要提交：`.env`、API Key、数据库口令、`uploads/`、Compose 数据目录
- 生产开启 `JWT_AUTH_ENABLED=true`，更换弱 `JWT_SECRET` / `ONLYOFFICE_JWT_SECRET`
- 联网搜索仅用于公开信息；敏感内容应拒绝
- 库内主要存路径与元数据，不落文件二进制（对象在 uploads/MinIO）

---

## License

MIT

## Acknowledgements

OnlyOffice · Milvus · OpenAI Compatible API · Vue.js · PostgreSQL · Element Plus
