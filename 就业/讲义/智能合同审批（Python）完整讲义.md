# 智能合同审批（Python）完整讲义

> 依据智能合同审批 Python 项目的当前代码、配置和企业级架构编写，不臆造。  
> 项目目标：基于 Python 技术栈开发一套企业级 AI 合同审批系统。  
> 核心技术路线：**FastAPI + LangChain + LangGraph + BGE-M3 + Milvus + BGE Reranker + Celery/Redis + PostgreSQL**。  
> 拼写：编排框架是 **LangGraph**，不是 LangChain Graph；向量模型是 **BGE-M3**；向量库是 **Milvus**。


| 英文 | 英语读音 | 中文谐音 |
| --- | --- | --- |
| FastAPI | **FAST**-A-P-I | 法斯特艾批艾 |
| LangChain | **LANG**-chain | 朗链 |
| LangGraph | **LANG**-graf | 朗格拉夫 |
| Celery | **SELL**-uh-ree | 赛勒瑞 |
| Redis | **RED**-iss | 瑞迪斯 |
| Milvus | **MILL**-vuhs | 米尔沃斯 |
| BGE | **B-G-E** | 比基伊 |
| Reranker | ree-**RANK**-er | 瑞然克 |
| OnlyOffice | **OHN**-lee-AW-fis | 欧力奥菲斯 |
| Alembic | **AL**-uh-mik | 阿勒米克 |


**目录（点击跳转）**

- [一、项目认知（给谁做、整体架构、业务流程）](#一项目认知给谁做整体架构业务流程)
  - [1.1 项目背景定位](#11-项目背景定位)
    - [1.1.1 你们项目给谁做的？](#111-你们项目给谁做的)
    - [1.1.2 这个项目是做什么的？](#112-这个项目是做什么的)
  - [1.2 项目整体架构](#12-项目整体架构)
    - [1.2.1 系统由哪些部分组成？](#121-系统由哪些部分组成)
    - [1.2.2 技术栈是怎么选型的？](#122-技术栈是怎么选型的)
    - [1.2.3 LangChain、LangGraph、BGE、Milvus 各是什么？](#123-langchainlanggraphbgemilvus-各是什么)
  - [1.3 项目业务流程](#13-项目业务流程)
    - [1.3.1 从登录到审批，整条业务怎么走？](#131-从登录到审批整条业务怎么走)
    - [1.3.2 上传之后，AI 审查任务是怎么跑的？](#132-上传之后-ai-审查任务是怎么跑的)
    - [1.3.3 用户提问后，答案是怎么来的？](#133-用户提问后答案是怎么来的)
- [二、项目模块（方案设计、功能实现、优化、问题解决）](#二项目模块方案设计功能实现优化问题解决)
  - [2.1 方案设计](#21-方案设计)
    - [2.1.1 企业级 AI 架构是怎么设计的？](#211-企业级-ai-架构是怎么设计的)
    - [2.1.2 BGE + Milvus + Rerank 的 RAG 方案是怎么设计的？](#212-bge--milvus--rerank-的-rag-方案是怎么设计的)
    - [2.1.3 风险门禁与审批状态机是怎么设计的？](#213-风险门禁与审批状态机是怎么设计的)
  - [2.2 功能实现](#22-功能实现)
    - [2.2.1 你们鉴权、多租户和 RBAC 是如何实现的？](#221-你们鉴权多租户和-rbac-是如何实现的)
    - [2.2.2 你们合同上传、编辑和版本管理是如何实现的？](#222-你们合同上传编辑和版本管理是如何实现的)
    - [2.2.3 你们 AI 审查链路是如何实现的？](#223-你们-ai-审查链路是如何实现的)
    - [2.2.4 你们知识库和智能问答是如何实现的？](#224-你们知识库和智能问答是如何实现的)
    - [2.2.5 你们审批、风控和风险整改是如何实现的？](#225-你们审批风控和风险整改是如何实现的)
    - [2.2.6 你们本地启动和生产验收是如何实现的？](#226-你们本地启动和生产验收是如何实现的)
  - [2.3 优化](#23-优化)
    - [2.3.1 模型调用链路做了哪些优化？](#231-模型调用链路做了哪些优化)
    - [2.3.2 知识库检索效果做了哪些优化？](#232-知识库检索效果做了哪些优化)
    - [2.3.3 后台任务执行稳定性做了哪些优化？](#233-后台任务执行稳定性做了哪些优化)
    - [2.3.4 系统安全边界做了哪些优化？](#234-系统安全边界做了哪些优化)
    - [2.3.5 RAG 质量评估和可观测性做了哪些优化？](#235-rag-质量评估和可观测性做了哪些优化)
  - [2.4 问题解决](#24-问题解决)
    - [2.4.1 AI 审查输出不稳定的问题是怎么解决的？](#241-ai-审查输出不稳定的问题是怎么解决的)
    - [2.4.2 风险未关闭仍可能提交审批的问题是怎么解决的？](#242-风险未关闭仍可能提交审批的问题是怎么解决的)
    - [2.4.3 跨租户数据越权的问题是怎么解决的？](#243-跨租户数据越权的问题是怎么解决的)
    - [2.4.4 合同文件下载和 OnlyOffice 回调安全问题是怎么解决的？](#244-合同文件下载和-onlyoffice-回调安全问题是怎么解决的)
    - [2.4.5 向量检索依据不可追溯的问题是怎么解决的？](#245-向量检索依据不可追溯的问题是怎么解决的)
    - [2.4.6 长耗时审查任务状态不可靠的问题是怎么解决的？](#246-长耗时审查任务状态不可靠的问题是怎么解决的)
- [三、面试讲解（四个亮点：学习 + 口语讲解）](#三面试讲解四个亮点学习--口语讲解)
  - [3.1 企业级 AI 架构设计](#31-企业级-ai-架构设计)
  - [3.2 BGE + Milvus + Rerank 检索链路](#32-bge--milvus--rerank-检索链路)
  - [3.3 风险门禁与审批状态机](#33-风险门禁与审批状态机)
  - [3.4 多租户、RBAC、审计和文件安全](#34-多租户rbac审计和文件安全)
- [四、项目边界与总结](#四项目边界与总结)

---



# 一、项目认知（给谁做、整体架构、业务流程）



## 1.1 项目背景定位



### 1.1.1 你们项目给谁做的？

- **使用方是谁**
  - 使用方是企业内部的法务、业务、风控和系统管理员。
  - 这个系统不是公网匿名合同工具，而是企业内部合同审查和审批平台。
  - 系统按 ++租户++ 隔离。++租户++ 可以理解成公司、事业部或独立业务单元。合同、审批、风险、知识库、用户都要带 `tenant_id`。
- **为什么要按租户分**
  - 合同里有客户名称、合同金额、付款条件、违约责任等敏感信息。
  - 如果只在前端隐藏菜单，不在后端按租户过滤，就可能出现 A 租户看见 B 租户合同的风险。
  - 所以后端要在查询、写入、文件下载、审批任务、知识库检索里都带上租户条件。
- **几类角色怎么用**
  - `reviewer`：上传合同、发起预分析、发起 AI 审查、处理风险、提交审批。
  - `legal_manager`：维护模板、标准条款、审批流，处理法务审批节点。
  - `admin`：管理用户、角色、权限、系统任务、生产配置和迁移状态。

```mermaid
flowchart TB
  SYS[一套智能合同审批系统]
  SYS --> T1[租户 A]
  SYS --> T2[租户 B]
  T1 --> U1[reviewer 上传与审查]
  T1 --> U2[legal_manager 法务审批]
  T1 --> U3[admin 组织与系统]
  T2 --> U4[只能看见租户 B 自己的数据]
```



### 1.1.2 这个项目是做什么的？

- **项目定位**
  - 这是基于 Python 后端架构开发的企业级智能合同审批系统。
  - 前端采用 Vue3 + Vite + Element Plus + OnlyOffice。
  - 后端采用 FastAPI，并围绕企业级 AI、权限、安全、任务和运维能力进行设计。
- **核心业务**
  - 合同上传。
  - 在线编辑。
  - 合同预分析。
  - AI 正式审查。
  - 风险同步和整改。
  - 风控规则评估。
  - 审批流。
  - 知识库检索和智能问答。
- **技术架构重点**
  - LLM 调用统一到 ++LangChain++。
  - AI 审查流程用 ++LangGraph++ 编排。
  - 向量化模型采用 ++BGE-M3++。
  - 向量库使用 ++Milvus++。
  - 召回后预留 ++BGE Reranker++ 精排。
  - 生产任务规划为 ++Celery + Redis++。
  - 观测规划为结构化日志、OpenTelemetry 和 Prometheus。

```mermaid
flowchart LR
  DOC[合同文件] --> EXT[正文抽取]
  EXT --> RAG[BGE + Milvus 检索依据]
  RAG --> LLM[LangChain 调 LLM]
  LLM --> RISK[风险点和修改建议]
  RISK --> GATE{风险是否关闭}
  GATE -->|否| BLOCK[禁止提交审批]
  GATE -->|是| FLOW[进入审批流]
```



## 1.2 项目整体架构



### 1.2.1 系统由哪些部分组成？

系统整体分七层。每一层职责清楚，不把模型、业务、任务、存储混在一起。

```mermaid
flowchart TB
  subgraph L1["1 接入层"]
    UI[Vue3 控制台：上传、审查、审批、问答、设置]
  end
  subgraph L2["2 API 应用层"]
    API[FastAPI：鉴权、租户、业务接口、审计]
  end
  subgraph L3["3 任务层"]
    CEL[Celery + Redis：审查任务、向量重建、报告生成]
    JOB[analysis_jobs / system_jobs 状态表]
  end
  subgraph L4["4 AI 编排层"]
    LC[LangChain：Prompt、ChatModel、JSON 输出]
    LG[LangGraph：retrieve -> llm_review -> validate_citations]
  end
  subgraph L5["5 检索层"]
    BGE[BGE-M3 Embedding 服务]
    MIL[Milvus 向量检索]
    RR[BGE Reranker 重排]
  end
  subgraph L6["6 存储层"]
    PG[(PostgreSQL 业务库)]
    FS[(Local / MinIO 合同文件)]
  end
  subgraph L7["7 运维观测层"]
    AUD[审计日志]
    OTEL[OpenTelemetry]
    PM[Prometheus]
  end
  UI --> API
  API --> CEL
  CEL --> JOB
  CEL --> LG
  LG --> LC
  LG --> BGE
  BGE --> MIL
  MIL --> RR
  API --> PG
  CEL --> PG
  API --> FS
  API --> AUD
  AUD --> OTEL
  OTEL --> PM
```

- **接入层**
  - 浏览器控制台负责上传、查看审查结果、处理风险、审批、问答和设置。
  - 前端不直接接触数据库，也不直接调用模型服务。
- **API 应用层**
  - FastAPI 负责业务接口、鉴权、多租户、RBAC、审计、文件访问。
  - FastAPI 不直接加载 BGE/PyTorch 模型。
- **任务层**
  - 当前代码已有 `analysis_jobs`、`system_jobs` 记录任务状态。
  - 企业生产推荐 Celery + Redis，审查、向量重建、报告生成可以分队列。
- **AI 编排层**
  - LangChain 管模型调用。
  - LangGraph 管 AI 审查子图。
  - 业务状态机、审批流、风控门禁不交给大模型。
- **检索层**
  - BGE-M3 负责向量化。
  - Milvus 负责向量召回。
  - BGE Reranker 负责精排。
- **存储层**
  - PostgreSQL 存合同、风险、审批、权限、审计、LLM 日志、知识库元数据。
  - Local 或 MinIO 存合同文件、版本文件、报告。
- **运维观测层**
  - 审计日志记录写操作。
  - LLM 日志记录模型调用。
  - OpenTelemetry 和 Prometheus 用于企业级监控。



### 1.2.2 技术栈是怎么选型的？

| 层级 | 企业级选型 | 选型原因 |
| --- | --- | --- |
| API 框架 | FastAPI + Uvicorn/Gunicorn | Python 主流 API 框架，适合 AI 后端 |
| 数据库 | PostgreSQL | 企业业务主库，支撑企业级合同业务数据 |
| ORM | SQLAlchemy 2 | Python 企业项目常用 ORM |
| 迁移 | Alembic | 表结构变更可追踪，不生产自动改表 |
| LLM 调用 | LangChain / langchain-openai | 统一 ChatModel、Prompt、输出解析 |
| AI 编排 | LangGraph | 把审查拆成检索、生成、引用校验 |
| Embedding | BGE-M3 | 中文合同、法规、长文本检索适合 |
| 模型服务 | Xinference / vLLM / TEI / 本地模型服务 | 模型独立部署，不塞进 API 进程 |
| 向量库 | Milvus | 企业级向量检索 |
| Rerank | BGE Reranker | 二阶段排序，提高依据质量 |
| 任务队列 | Celery + Redis | Python 生产主流异步任务方案 |
| 在线编辑 | OnlyOffice | 合同在线预览和编辑 |
| 权限 | JWT + RBAC + tenant_id | 登录、授权、多租户隔离 |
| 测试 | pytest + smoke + Playwright | 后端、接口、浏览器三层验收 |
| 观测 | 审计 + llm_call_logs + OpenTelemetry + Prometheus | 可追踪、可排障、可统计 |



### 1.2.3 LangChain、LangGraph、BGE、Milvus 各是什么？

| 技术 | 在项目里做什么 | 不要误解成什么 |
| --- | --- | --- |
| LangChain | 统一 LLM 调用、Prompt、输出解析 | 不是业务状态机 |
| LangGraph | 编排 AI 审查子图 | 不决定合同能不能审批 |
| BGE-M3 | 把合同片段、法规条款转成向量 | 不是写答案的大模型 |
| Milvus | 存向量并做相似度召回 | 不存合同主业务状态 |
| BGE Reranker | 对召回结果二次排序 | 不替代 Milvus |
| Celery | 跑后台耗时任务 | 不是接口框架 |
| Redis | Celery broker / backend | 不是业务主库 |
| OnlyOffice | 在线编辑合同 | 不做 AI 审查 |

可以这样记：++LangChain 管模型调用，LangGraph 管 AI 流程，BGE 管向量，Milvus 管检索，业务状态机管审批边界++。



## 1.3 项目业务流程



### 1.3.1 从登录到审批，整条业务怎么走？

```mermaid
flowchart TD
  LOGIN[登录] --> JWT[JWT + 用户角色]
  JWT --> UPLOAD[上传合同]
  UPLOAD --> PRE[预分析]
  PRE --> REVIEW[AI 正式审查]
  REVIEW --> SYNC[同步风险项]
  SYNC --> FIX[风险整改]
  FIX --> ASSESS[风控评估]
  ASSESS --> SUBMIT{提交审批}
  SUBMIT -->|有 open 风险| BLOCK[409 拦截]
  SUBMIT -->|风险关闭| FLOW[创建审批实例]
  FLOW --> TASK[审批任务]
  TASK --> DECISION[通过或驳回]
```

- 登录后拿到 JWT。
- 上传合同后创建合同记录和版本记录。
- 预分析识别合同类型、审查立场、审查重点。
- 正式审查进入后台任务。
- 审查结果同步成风险项。
- 风险未关闭不能提交审批。
- 审批任务按流程节点推进。



### 1.3.2 上传之后，AI 审查任务是怎么跑的？

```mermaid
flowchart LR
  A[上传合同] --> B[保存文件和合同记录]
  B --> C[抽取正文]
  C --> D[创建 AnalysisJob]
  D --> E[后台任务]
  E --> F[BGE + Milvus 检索依据]
  F --> G[LangGraph 审查子图]
  G --> H[LangChain 调 LLM]
  H --> I[JSON 审查结果]
  I --> J[validate_citations]
  J --> K[保存结果并推送进度]
```

- `AnalysisJob` 记录任务状态。
- Socket.IO 推送审查进度。
- 本地低并发可用线程或 DB 状态表，生产采用 Celery + Redis。
- AI 子图只处理 AI 部分，不做审批落库决策。



### 1.3.3 用户提问后，答案是怎么来的？

```mermaid
flowchart LR
  Q[用户问题] --> E[BGE-M3 向量化]
  E --> V[Milvus topK 召回]
  V --> R[BGE Reranker 精排]
  R --> C[拼接依据上下文]
  C --> L[LangChain 调 LLM]
  L --> A[答案 + 引用]
```

- 用户问题先在本租户知识库里检索。
- 检索结果作为依据进入 Prompt。
- LLM 只根据依据组织答案。
- 答案要带引用，方便回查来源。
- 没有 BGE 服务时，开发环境可以明确降级为 `keyword_fallback`；生产不能静默降级。

---



# 二、项目模块（方案设计、功能实现、优化、问题解决）



## 2.1 方案设计



### 2.1.1 企业级 AI 架构是怎么设计的？

- **目标**
  - 不把模型调用散落在各个路由里。
  - 不把 BGE 模型塞进 FastAPI 主进程里。
  - AI 流程可追踪、可替换、可观测。
- **设计**
  - FastAPI 负责业务 API。
  - LangChain 负责 LLM 调用入口。
  - LangGraph 负责编排 AI 审查子图。
  - BGE-M3 独立部署成 Embedding 服务。
  - Milvus 负责向量召回。
  - BGE Reranker 负责重排。
  - Celery + Redis 负责耗时任务。

```mermaid
flowchart TB
  API[FastAPI] --> TASK[Celery + Redis]
  TASK --> GRAPH[LangGraph]
  GRAPH --> RAG[BGE + Milvus + Rerank]
  GRAPH --> LC[LangChain ChatModel]
  LC --> OUT[结构化 JSON]
  OUT --> DB[(PostgreSQL)]
```



### 2.1.2 BGE + Milvus + Rerank 的 RAG 方案是怎么设计的？

- **为什么用 BGE**
  - 合同和法规是中文长文本，语义表达变化多。
  - BGE-M3 更适合企业私有化 RAG。
- **为什么用 Milvus**
  - 知识库会增长，向量检索需要专门的向量库。
  - Milvus 能承接法规、标准条款、案例、合同片段。
- **为什么加 Rerank**
  - Milvus topK 负责召回，不负责最终精排。
  - Reranker 能把最相关依据排到前面，减少噪音。

```mermaid
flowchart TD
  DOC[法规 / 条款 / 案例] --> CHUNK[切片]
  CHUNK --> EMB[BGE-M3]
  EMB --> MIL[(Milvus)]
  Q[问题 / 合同片段] --> QE[BGE-M3]
  QE --> TOPK[Milvus topK]
  TOPK --> RR[BGE Reranker]
  RR --> EVID[最终依据]
  EVID --> PROMPT[进入 Prompt]
```



### 2.1.3 风险门禁与审批状态机是怎么设计的？

- AI 负责识别风险。
- 风险处理由业务人员完成。
- 状态机决定动作是否合法。
- 审批流按节点生成任务。
- 风险未关闭时，不能提交审批。

```mermaid
stateDiagram-v2
  [*] --> draft
  draft --> reviewed: AI 审查完成
  reviewed --> approval_pending: 风险关闭后提交审批
  approval_pending --> approved: 审批通过
  approval_pending --> rejected: 审批驳回
  approved --> signed: 标记签署
  rejected --> reviewed: 修改后重新提交
```



## 2.2 功能实现



### 2.2.1 你们鉴权、多租户和 RBAC 是如何实现的？

- 用户登录后返回 JWT。
- 后端解析成 `Principal`。
- `Principal` 包含 `user_id`、`tenant_id`、`role`、`department_id`。
- 查询和写操作都校验 `tenant_id`。
- 权限点存到 `role_permissions`。
- 系统、组织、知识库写接口用 `require_permission`。

```mermaid
flowchart LR
  REQ[请求] --> JWT[解析 JWT]
  JWT --> P[Principal]
  P --> T[tenant_id 校验]
  P --> R[RBAC 权限校验]
  T --> DATA[本租户数据]
  R --> API[允许访问]
```



### 2.2.2 你们合同上传、编辑和版本管理是如何实现的？

- 上传时保存文件，写 `contracts` 表。
- 上传归属来自登录主体，不信任前端表单 `userId`。
- DOCX、PDF、TXT 分别抽取正文。
- OnlyOffice 用于在线编辑。
- 文件下载使用签名 token 或登录权限校验。
- 编辑、替换条款、追加条款、强制保存都会创建版本快照。
- 增量审查根据版本 diff 找变化。



### 2.2.3 你们 AI 审查链路是如何实现的？

- 创建 `AnalysisJob`。
- 后台任务执行审查流程。
- 步骤包括：正文抽取、知识检索、主体核验、硬规则检查、LLM 审查、印章核验、保存结果。
- LangGraph 子图包括：`retrieve`、`llm_review`、`validate_citations`。
- 结果保存到合同审查结果字段，并可同步成风险项。



### 2.2.4 你们知识库和智能问答是如何实现的？

- `vector_documents` 存知识库文档元数据和正文。
- BGE-M3 把内容转成向量。
- Milvus 存向量。
- `/knowledge/rebuild` 重建向量索引。
- `/qa/ask` 根据用户问题检索依据，再调用 LLM 回答。
- 答案要带引用信息。



### 2.2.5 你们审批、风控和风险整改是如何实现的？

- 审查结果可同步为风险项。
- 风险项有状态：open、resolved 等。
- 风控规则支持关键词、正则、缺失条款、金额、风险状态等。
- 提交审批时先走状态机校验。
- 审批任务按 assignee_user_id 或 assignee_role 校验处理权限。



### 2.2.6 你们本地启动和生产验收是如何实现的？

| 验收项 | 命令或接口 |
| --- | --- |
| 后端单测 | `pytest -q` |
| 基础 smoke | `python scripts/smoke_api.py` |
| 深链路 smoke | `python scripts/smoke_deep_flow.py` |
| 生产 smoke | `python scripts/smoke_prod_api.py` |
| BGE + Milvus | `python scripts/check_embedding_milvus.py` |
| 健康检查 | `/api/system/health` |
| 存活探针 | `/api/system/liveness` |
| 就绪探针 | `/api/system/readiness` |



## 2.3 优化



### 2.3.1 模型调用链路做了哪些优化？

- 将 LLM 调用集中到 `LLMService`，避免各业务接口直接拼 Prompt、直接调模型。
- Prompt、模型参数、异常处理、日志记录统一封装，降低不同模块输出风格不一致的问题。
- 使用 LangChain 统一 ChatModel 接入方式，后续切换 OpenAI-compatible、本地模型或企业模型网关时，只需要调整模型适配层。
- 结构化输出按统一解析策略处理，提升 AI 审查结果落库、风险同步和前端展示的稳定性。
- 优化后模型链路从“分散调用”变成“统一服务入口”，可维护性、可替换性和排障效率明显提升。



### 2.3.2 知识库检索效果做了哪些优化？

- 将合同条款、制度文件、法规依据统一切片后写入 Milvus，提升知识检索的结构化程度。
- 向量化模型采用 BGE-M3，增强中文合同、长文本条款和法规语义召回能力。
- 在 Milvus topK 召回后接入 BGE Reranker，对候选依据进行二次精排，减少“召回到了但排不靠前”的问题。
- 检索结果保留来源、页码、片段、相似度和重排分数，方便审查结论回溯。
- 优化后问答和审查不只依赖大模型常识，而是优先基于本租户知识库证据生成答案。



### 2.3.3 后台任务执行稳定性做了哪些优化？

- 合同 AI 审查、知识库重建、批量向量化等耗时操作从接口请求中剥离，避免 HTTP 请求长时间阻塞。
- 任务状态统一写入 `AnalysisJob`，前端通过接口和 Socket.IO 获取进度，不依赖页面一直等待。
- 生产任务层采用 Celery + Redis，支持任务队列、失败重试、并发控制和执行隔离。
- 审查任务按 `pending / running / completed / failed` 管理，异常时能保留错误信息，便于管理员定位。
- 优化后系统在大文件审查、多人同时提交和模型响应较慢时更稳定。



### 2.3.4 系统安全边界做了哪些优化？

- 生产环境强制 JWT 鉴权，禁止调试型用户头绕过身份校验。
- CORS 改为显式白名单，避免任意来源访问企业内部接口。
- JWT secret、OnlyOffice secret 和默认管理员口令增加启动校验，弱配置直接阻断上线。
- 登录增加失败锁定和 IP 限流，降低爆破风险。
- Socket.IO 握手、文件下载、OnlyOffice 回调都纳入鉴权和白名单控制。
- 写操作自动记录审计日志，提升安全追踪和合规留痕能力。



### 2.3.5 RAG 质量评估和可观测性做了哪些优化？

- 建立索引规模检查：文档数、切片数、Milvus 向量数，避免知识库为空还继续回答。
- 记录召回配置：topK、score_threshold、rerank_topN，便于分析答案质量波动。
- 对 Embedding、Milvus 检索、Rerank、LLM 生成分别记录耗时，定位性能瓶颈。
- 答案保留引用依据，审查结论通过 `validate_citations` 做基础校验。
- 优化后 RAG 链路可从“能回答”进一步提升到“能追踪、能评估、能调优”。



## 2.4 问题解决



### 2.4.1 AI 审查输出不稳定的问题是怎么解决的？

- **问题表现**：合同审查依赖 LLM，模型可能出现字段缺失、风险等级不规范、引用依据为空、输出格式不稳定等问题。
- **方案设计**：将审查流程拆成“合同解析、规则检索、模型审查、结构化解析、引用校验、结果入库”几个步骤。
- **技术落地**：通过 LangGraph 编排 AI 子图，通过 LangChain 统一 Prompt 和 ChatModel，通过结构化解析约束输出格式。
- **质量控制**：审查结果必须带风险等级、问题描述、修改建议和依据引用，引用再通过 `validate_citations` 校验。
- **解决效果**：AI 输出可以稳定落库、同步风险项，并支撑前端审查报告展示。



### 2.4.2 风险未关闭仍可能提交审批的问题是怎么解决的？

- **问题表现**：如果只在前端提示风险，用户仍可能绕过页面直接调用提交审批接口。
- **方案设计**：把“风险是否关闭”设计为后端审批门禁，而不是前端展示逻辑。
- **技术落地**：提交审批前查询合同关联风险项，存在 `open` 状态风险时返回 409，不创建审批实例。
- **业务闭环**：风险项需要整改、评估、关闭后，审批流程才允许继续推进。
- **解决效果**：AI 审查结果真正参与业务决策，合同审批从“看报告”变成“风险闭环控制”。



### 2.4.3 跨租户数据越权的问题是怎么解决的？

- **问题表现**：合同、知识库、审批任务都属于企业敏感数据，如果接口只按主键查询，可能出现 A 租户访问 B 租户数据。
- **方案设计**：所有核心业务表带 `tenant_id`，后端查询、写入和下载统一做租户边界校验。
- **技术落地**：接口从 JWT Principal 获取当前用户和租户，不信任前端传入的 userId、tenantId。
- **权限控制**：合同访问走 `can_access_contract`，写操作走 `require_tenant_row`，知识库检索只查当前租户索引。
- **解决效果**：租户隔离从页面级控制下沉到后端数据访问层，降低越权访问风险。



### 2.4.4 合同文件下载和 OnlyOffice 回调安全问题是怎么解决的？

- **问题表现**：合同文件包含敏感内容，下载接口和在线编辑回调如果缺少边界控制，容易造成文件泄露或服务端请求风险。
- **方案设计**：文件访问按“身份校验 + 权限校验 + 签名控制 + 回调白名单”设计。
- **技术落地**：普通下载校验 JWT 和合同访问权；分享式下载使用短期签名 token；OnlyOffice 回调校验 JWT。
- **回调防护**：OnlyOffice 回调下载 URL 限制 scheme、host、port、大小和超时时间，生产环境必须配置白名单。
- **解决效果**：合同文件访问链路可控，在线编辑能力不突破系统安全边界。



### 2.4.5 向量检索依据不可追溯的问题是怎么解决的？

- **问题表现**：RAG 如果只返回答案，不返回依据来源，法务无法判断答案是否可靠，也不方便复核。
- **方案设计**：把“答案 + 引用依据”作为知识问答和 AI 审查的标准输出结构。
- **技术落地**：切片入库时保存文档 ID、文件名、页码、片段内容和租户信息，检索结果带 score 和 rerank_score。
- **引用校验**：AI 审查生成后校验引用是否来自实际召回片段，避免凭空编造依据。
- **解决效果**：每条结论都能回查到合同片段、制度条款或法规依据，提升系统可信度。



### 2.4.6 长耗时审查任务状态不可靠的问题是怎么解决的？

- **问题表现**：合同审查、向量化、知识库重建都可能耗时较长，如果只靠同步接口等待，容易出现超时、重复提交和用户不知道进度的问题。
- **方案设计**：采用“接口提交任务 + 后台异步执行 + 状态表记录 + 实时进度推送”的任务架构。
- **技术落地**：接口创建 `AnalysisJob` 后立即返回任务 ID，后台任务更新状态和进度，Socket.IO 向前端推送执行阶段。
- **失败处理**：任务失败时写入错误信息，前端能展示失败原因，管理员可以根据任务状态排查。
- **解决效果**：长任务从阻塞式调用变成可跟踪、可恢复、可排障的企业级任务链路。

---



# 三、面试讲解（四个亮点：学习 + 口语讲解）



## 3.1 企业级 AI 架构设计



### 3.1.1 学习

- **亮点是什么**
  - LLM 调用统一到 LangChain。
  - AI 流程用 LangGraph 编排。
  - 业务状态机不交给大模型。
- **为什么这样做**
  - 合同审查需要结构化输出、引用依据、任务进度和业务门禁。
  - 单次 Prompt 不够稳定，也不好维护。
- **边界**
  - 当前已接入 LangChain ChatOpenAI。
  - PromptTemplate 和 PydanticOutputParser 版本化是继续增强项。



### 3.1.2 讲解

这个项目不是简单把合同全文丢给大模型。我们把 AI 层拆成两部分：LangChain 统一模型调用，LangGraph 编排审查子图。

正式审查时，先 retrieve 检索依据，再 llm_review 生成结构化 JSON，最后 validate_citations 校验引用。这样每个步骤都能追踪，也方便后续加日志、重试和评测。

同时，合同能不能提交审批不是大模型决定的，而是后端状态机决定的。这样既利用了 AI 的审查能力，又保证企业流程安全可控。



## 3.2 BGE + Milvus + Rerank 检索链路



### 3.2.1 学习

- **亮点是什么**
  - BGE-M3 做向量化。
  - Milvus 做第一阶段召回。
  - BGE Reranker 做第二阶段精排。
- **为什么这样做**
  - 合同和法规表达灵活，关键词容易漏。
  - 向量召回可能带噪音，Rerank 能提高排序质量。
- **怎么验收**
  - `check_embedding_milvus.py`。
  - 期望 `mode=vector`。
  - 期望 `searchHits > 0`。



### 3.2.2 讲解

RAG 这块采用企业常见的两阶段检索。第一阶段用 BGE-M3 把问题和知识库切片转成向量，然后在 Milvus 里召回候选依据。第二阶段用 BGE Reranker 对候选结果重新排序。

这样做的好处是，像“付款期限”“结算周期”“账期”这种说法不完全一样但语义相近的问题，BGE 能召回；Reranker 再把最贴近当前问题的依据排到前面。

另外模型不是放在 FastAPI 进程里跑，而是独立服务化。这样 API 服务稳定，模型推理也能单独扩容。



## 3.3 风险门禁与审批状态机



### 3.3.1 学习

- AI 识别风险。
- 风险项落库。
- 业务人员处理风险。
- 状态机判断能不能提交审批。
- 审批任务按流程节点推进。

```mermaid
flowchart LR
  REVIEW[AI 审查] --> RISK[风险项]
  RISK --> OPEN{是否还有 open 风险}
  OPEN -->|有| DENY[禁止提交审批]
  OPEN -->|无| FLOW[创建审批流]
```



### 3.3.2 讲解

我会把这块讲成“AI 给建议，系统管流程”。AI 可以识别付款、验收、违约、争议解决这些风险点，但它不直接决定合同能不能过。

用户提交审批时，后端状态机会检查合同是否已经审查、风险是否关闭。如果还有 open 风险，就返回 409，不创建审批实例。

这就是企业系统里很重要的边界：模型提高效率，流程保证可控。



## 3.4 多租户、RBAC、审计和文件安全



### 3.4.1 学习

- 登录主体统一成 Principal。
- 数据按 tenant_id 隔离。
- 权限点存在 role_permissions。
- 文件下载用签名 token 或合同访问权。
- 写操作进 audit_logs。
- OnlyOffice 回调要 JWT 和白名单。



### 3.4.2 讲解

安全这块我会从 Principal 讲。用户登录后，后端解析出 user_id、tenant_id、role 和 department_id，后面的合同、审批、知识库访问都基于这个主体。

比如上传合同时，归属来自登录主体，不信前端传来的 userId。下载文件时，要么有后端签名的短期 token，要么必须登录并通过合同访问权校验。

生产环境还做了强制 JWT、弱密钥拒绝启动、默认弱口令禁止、OnlyOffice 回调校验和写操作审计。这样不是只把功能跑起来，而是按企业系统安全边界来做。

---



# 四、项目边界与总结



## 4.1 已完成的部分

- 前端可访问、可登录。
- 合同上传、预分析、AI 审查、风险同步、风控评估、审批主链路已跑通。
- 生产 smoke 已能在独立 production 进程通过。
- JWT、RBAC、多租户、审计、文件签名下载、OnlyOffice 回调安全已完成主体。
- LangChain 和 LangGraph 已接入。
- BGE 架构配置、脚本和文档已完善。



## 4.2 仍需要继续做的部分

- 生产正式启用 Celery + Redis。
- 启动真实 BGE 服务后，完成 `mode=vector` 的 Milvus 验收。
- Rerank 客户端继续加深，把 `rerank_score` 真正纳入排序。
- PromptTemplate 与 PydanticOutputParser 版本化。
- OpenTelemetry + Prometheus 接入。
- 扫描 PDF、表格、印章等多模态合同可参考 ColPali 页图检索继续扩展。



## 4.3 面试总口径

这个项目可以这样总结：

> 我做的是一个企业内部智能合同审批系统。它不是简单调用大模型，而是围绕合同审查业务做了完整闭环：合同上传、在线编辑、AI 审查、RAG 依据检索、风险整改、风控门禁、审批流和审计。
>
> 技术上，后端基于 Python FastAPI 构建。AI 层采用企业主流方案：LangChain 统一模型调用，LangGraph 编排审查子图，BGE-M3 做向量化，Milvus 做向量检索，BGE Reranker 做精排，生产任务规划用 Celery + Redis。
>
> 项目里特别强调边界：大模型只负责审查建议和依据生成，合同状态机、风险门禁、审批权限都由后端业务代码控制。这样既利用 AI，又保证企业流程安全可控。

