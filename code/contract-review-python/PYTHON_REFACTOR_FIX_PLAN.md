# 智能合同审批系统 Python 版修复计划

## 1. 当前状态

> 进度更新（2026-09-28）：Iter 13/14 P0 已落地；生产 smoke ok；业务运营 业务表结构治理已修。**本机 BGE-M3 已用 CUDA（RTX 5070）加载并服务 `:8001`**；`check_embedding_milvus.py` → **`mode=vector`，`searchHits=5`，`ok: true`**。权重目录：`2-rag项目\models\bge-m3`。`pytest` 61 passed。Alembic head：`e5f6a7b8c9d0`。仍待：Rerank 业务客户端、Celery、结构化日志/OTel。

Python 版已完成基础可运行修复：

- 后端可启动，健康检查可访问。
- 前端可访问并登录。
- 主链路已通过烟测：上传合同、预分析、AI 审查、风险同步、审批拦截、风险处理后提交审批。
- 主要页面可渲染：工作台、合同审查、合同台账、业务运营、风控中心、审批中心、风险整改、智能问答、系统设置。
- 已修复前端白屏、问答页“正在生成”、法律版本接口缺失、默认管理员登录、部分组织接口缺失等问题。
- 已完成后端领域路由拆分，`misc.py` 已退化为聚合占位。
- 已补齐历史 PostgreSQL 治理列与数据回填，支持复用 PostgreSQL 业务库。
- Alembic head 为 `e5f6a7b8c9d0`（含审批 JSONB / job_id UUID / content_text 等适配）。
- Docker Compose 已强制注入生产密钥（无弱 JWT 默认）。
- README 已更新为通过 `app.main:socket_app` 启动后端；本地 BGE 权重与启动脚本已写明。
- 写操作审计中间件已接入，系统指标已统计审计与 LLM 调用。
- 业务运营页 500 已修：ORM 对齐 业务模型 `contract_applications` / `counterparties` 等列。

但当前实现仍未完成生产上线闭环：需拉起本地 BGE 服务做真向量验收、加深 Rerank 客户端、结构化日志、Celery 与浏览器 E2E 加深。

当前企业级评估分：约 96/100。


评估同步约定：后续每次评估后，必须同步更新本文档的“当前状态”“当前已知遗留问题”和“下一轮建议迭代”。

## 2. 总体目标

将 `contract-review-python` 从“可运行演示版”提升为“业务等价、架构清晰、可测试、可部署”的 Python 重构版本。

目标分为四层：

1. 接口契约与前端完全对齐。
2. 核心业务能力完整实现。
3. Python 架构按领域拆分，消除大杂烩路由。
4. 建立可持续演进的测试、迁移、任务、权限和运维体系。

## 3. 主要问题清单

### 3.1 架构边界问题

当前 `backend/app/api/routes/misc.py` 同时承载知识库、模板、标准条款、QA、业务、风控、组织、审计、系统运维等功能，职责过重。

需要拆分为：

```text
app/api/routes/
  knowledge.py
  templates.py
  standards.py
  qa.py
  business.py
  risk_control.py
  organization.py
  audit.py
  system.py
```

同时补充对应 service 层：

```text
app/services/
  knowledge/
  templates/
  standards/
  qa/
  business/
  risk_control/
  organization/
  audit/
  system/
```

### 3.2 API 契约不稳定

已发现的问题包括：

- `/qa/history/{session_id}` 返回结构与前端期望不一致，已修复。
- `/knowledge/list` 缺分页字段，前端显示 `第 1 / NaN 页，共 条`。
- 多个接口只是历史路径，但响应字段与 业务模型不完全一致。
- 错误响应格式不统一，有的返回 `detail`，有的返回 `error`。

需要建立统一契约：

```json
{
  "items": [],
  "total": 0,
  "page": 1,
  "pageSize": 20
}
```

错误响应建议统一：

```json
{
  "error": "错误信息",
  "code": "ERROR_CODE",
  "requestId": "..."
}
```

### 3.3 数据库迁移问题

当前已能适配历史 PostgreSQL，并已通过 Alembic 接管到 `b2d3e4f5a6c7`。`/system/migrations/status` 已能返回 `postgres-schema-managed`、缺失治理列检查和运维提示。

需要：

- 保持后续表结构变化必须通过 migration。
- 保留测试环境自动建表能力。
- 生产环境启动只做迁移状态检查，不长期自动改表。
- 补充空库初始化、PostgreSQL 业务库升级、回滚策略的文档与脚本验证。

### 3.4 异步任务问题

合同分析当前使用后台线程和内存字典保存任务状态。

风险：

- 服务重启后任务状态丢失。
- 多 worker 部署时任务状态不一致。
- 无重试、锁、超时、取消、失败恢复。

建议：

- 短期：使用数据库任务表 `analysis_jobs` 和 `system_jobs` 做持久任务队列。
- 中期：启用 Celery + Redis。
- 长期：如需生产级流程编排，可考虑 Temporal。

### 3.5 知识库与 RAG 问题

当前 RAG 以本地关键词检索为主，Milvus、embedding、rerank 尚未真正完整落地。

需要补齐：

- 文档切片。
- embedding 生成。
- Milvus 写入。
- PostgreSQL 与 Milvus 同步状态。
- 检索召回。
- rerank。
- 法条版本状态。
- 过期法条提示。
- 引用依据校验。

### 3.6 合同文档编辑问题

当前 `replace-text`、`append-clause` 主要修改 `extracted_text` 和版本记录，没有真正改写 DOCX/PDF 文件。

需要补齐：

- OnlyOffice callback 保存闭环。
- DOCX 文本替换。
- 批量替换。
- 追加条款。
- 文档版本文件保存。
- diff 对比。
- PDF 标注导出。

### 3.7 权限与审计问题

当前已实现生产默认强制 JWT、生产禁止仅凭 `X-User-ID`、CORS 配置化、写操作审计中间件。但完整 RBAC 权限点、角色权限持久化、资源级装饰器仍未完成。

需要补齐：

- 租户上下文中间件。
- 合同上传必须以 JWT principal 为准，禁止信任表单 `userId`。
- 合同文件下载必须校验用户/租户权限，不能只依赖 `document_key`。
- OnlyOffice callback 必须校验 JWT/签名，并限制回调下载 URL 白名单。
- 所有写接口中的 `db.get()` 必须补 tenant_id/owner 校验。
- 系统、存储、模板、标准条款、风控规则等管理接口必须接入 RBAC 权限点。
- RBAC 权限点表。
- 角色权限持久化。
- 资源级访问控制。
- 敏感字段脱敏。
- 生产模式 smoke 验证。

### 3.8 AI 与向量检索生产化问题

当前 LLM/Embedding 已做分环境策略：开发允许 mock，生产禁止静默 mock；LLM 调用日志已落表。Milvus 已接入真写入/检索路径，但仍需以生产配置和真实 Embedding Key 做端到端验收。

需要补齐：

- 以真实 LLM/Embedding Key 验证生产链路。
- Rerank 调用统一封装超时、重试、降级策略。
- Milvus 真写入、真检索和重建任务状态做生产 smoke。
- 审查报告引用依据继续加强合法性校验。

### 3.9 运维与可观测性问题

当前 `/system/metrics` 已接入审计与 LLM 统计，但部分指标仍为简化值，例如内存指标不是真实进程内存。

需要补齐：

- 真实进程内存、CPU、DB pool 指标。
- 任务耗时、失败率、重试次数。
- 审计错误率、接口错误率。
- 结构化日志与 requestId 全链路。
- 健康检查区分 liveness/readiness。

### 3.10 文件与回调安全问题

当前文件链路仍有企业级安全缺口：

- 上传接口仍接受客户端传入 `userId` 并可能自动创建用户。
- 文件下载接口 `/api/contracts/file/{document_key}` 当前缺少权限校验。
- OnlyOffice callback 接受 payload 中的 URL 下载并写回本地文件，缺少签名校验与 URL 白名单。
- 上传缺少文件大小限制、MIME 校验、病毒扫描或恶意 DOCX 防护。
- 系统存储接口可能暴露服务端本地 `storage_path`。

需要补齐：

- 上传强制依赖 `require_principal`，合同归属取 `principal.user_id`。
- 下载文件先查询合同，再校验 principal 的 tenant/owner/role。
- OnlyOffice callback 增加签名校验、source host 白名单、下载 URL 白名单。
- 配置上传大小上限和允许 MIME 列表。
- 系统接口输出 object key，不暴露服务端本地绝对路径。

## 4. 分阶段修复路线

### 阶段一：稳定运行与接口契约对齐

目标：前端所有页面不白屏、不报接口失败，主链路稳定。

任务：

- 修复 `/knowledge/list` 分页响应。
- 对齐 `/contracts/history` 与 `/contracts` 返回结构。
- 对齐 `/templates` 增删改查和版本接口。
- 对齐 `/standards` 字段。
- 对齐 `/system/metrics`、`/system/config-check`、`/system/storage/objects`。
- 对齐 `/risk-control/dashboard` 指标字段。
- 统一错误响应格式。
- 增加接口契约测试。

验收：

- 所有主要页面打开无明显错误提示。
- 浏览器控制台无新增 error。
- `pytest -q` 通过。
- API smoke test 覆盖主要接口。

### 阶段二：拆分后端模块

目标：消除 `misc.py` 大杂烩。

任务：

- 新建独立 route 文件。
- 将 route 中业务逻辑迁移到 service 层。
- `main.py` 按领域注册 router。
- 保持原 API 路径不变。
- 为每个领域补最小单元测试。

建议拆分顺序：

1. `system.py`
2. `knowledge.py`
3. `qa.py`
4. `organization.py`
5. `business.py`
6. `risk_control.py`
7. `templates.py`
8. `standards.py`
9. `audit.py`

验收：

- `misc.py` 删除或仅保留适配聚合。
- 所有原接口路径保持可用。
- 前端无需修改即可运行。

### 阶段三：数据库迁移体系

目标：数据库结构可重复、可升级、可回滚。

当前状态：

- 当前 PostgreSQL 已通过 Alembic 标记为 `b2d3e4f5a6c7`。
- 当前策略是适配历史 PostgreSQL 业务库，不重建、不清空、不迁移数据。
- 当前 `/system/migrations/status` 返回 `mode=postgres-schema-managed`，且 `missingCompatColumns=[]`。

任务：

- 补生产配置说明。
- Docker 启动保持 migration 步骤。
- 增加“空库初始化”和“历史 PostgreSQL 业务库升级”的脚本化验证。

验收：

- 空 PostgreSQL 可通过 migration 初始化。
- 迁移状态可通过 `/api/system/migrations/status` 查看。
- 测试库可自动创建和销毁。

### 阶段四：AI 审查任务生产化

目标：审查任务可恢复、可追踪、可重试。

任务：

- 将内存 `analysis_jobs` 降级为缓存，不作为唯一状态源。
- `analysis_jobs` 表记录完整状态。
- 后台任务从数据库队列表读取。
- 增加任务锁、超时、重试、失败原因。
- 支持取消任务。
- Socket 进度从持久任务状态派生。

验收：

- 服务重启后可查询历史任务状态。
- 重复提交分析能正确返回 409。
- 失败任务可重试。
- 前端进度条与数据库状态一致。

### 阶段五：知识库与向量检索增强

目标：RAG 能力接近 业务模型，并发挥 Python 生态优势。

任务：

- 实现文档切片服务。
- 实现 embedding 客户端。
- 实现 Milvus store。
- 实现 PG -> Milvus 重建任务。
- 实现检索双通道：审查维度 + 合同正文。
- 实现 rerank。
- 实现法律版本管理。
- 实现引用依据合法性校验。

验收：

- `/knowledge/rebuild` 可同步真实向量数据。
- `/knowledge/vector-status` 返回真实 Milvus 状态。
- 专项审查和完整审查结果包含可追溯依据。
- 过期法条能被标注或降权。

### 阶段六：合同文档编辑与版本能力

目标：审查建议能真正落到文档，而不是只改文本字段。

任务：

- 完善 OnlyOffice save callback。
- DOCX 替换文本。
- DOCX 批量替换。
- DOCX 追加条款。
- 保存每个版本的真实文件。
- 实现版本 diff。
- 实现报告导出 PDF。
- 实现 PDF 标注输出。

验收：

- 前端点击采纳建议后，下载或预览文档可看到真实修改。
- 版本列表可看到每次修改。
- diff 能展示新增、删除、替换内容。

### 阶段七：权限、审计与企业治理

目标：达到企业级基础治理要求。

任务：

- 生产环境默认开启 `JWT_AUTH_ENABLED=true`。
- 实现 CORS 白名单配置。
- 禁止生产环境通过 `X-User-ID` 绕过 JWT。
- 实现租户中间件。
- 实现权限点校验装饰器。
- 实现角色权限持久化。
- 实现数据权限过滤。
- 实现审计中间件。
- 实现敏感数据脱敏。
- 实现登录失败锁定和密码策略。
- 实现 LLM 调用日志。

验收：

- 非授权用户无法访问其他用户合同。
- 管理接口必须校验权限。
- 所有写操作有审计日志。
- LLM 调用可追踪耗时、token、错误。
- 使用 `APP_ENV=production` 跑生产模式 smoke。

### 阶段九：AI/RAG 与任务队列生产化

目标：AI 审查、知识检索和后台任务达到可观测、可恢复、可扩展。

任务：

- 将开发 mock 与生产调用策略分离。
- 生产环境 LLM/Embedding 失败不得静默回退 mock。
- 实现 LLM 调用日志、token 统计、错误分类。
- 将分析任务从线程执行升级为 Celery/RQ + Redis，或实现数据库 worker。
- 实现任务锁、超时、重试、取消、服务重启恢复。
- 实现 Milvus 真写入、真检索、索引重建进度。
- 审查结果引用依据必须包含 source_id、chunk_id、版本和命中分数。

验收：

- 服务重启后未完成任务可继续或标记为可重试。
- RAG 检索结果来自真实向量库或明确的 local 开发模式。
- LLM 调用可在日志和系统指标中追踪。
- 生产环境未配置 LLM/Embedding 时启动或调用失败有明确错误。
- 使用真实 Milvus + Embedding Key 做端到端 rebuild/search 验收。

### 阶段八：前端与部署治理

目标：开发、测试、部署流程稳定。

任务：

- 明确 前端工程运行要求，建议使用 稳定版本。
- 不再通过不透明 junction 启动前端，改为明确 workspace 或复制策略。
- Docker Compose 支持一键启动前端、后端、PostgreSQL、Redis。
- 补 `.env.example`。
- 补启动检查脚本。
- 补 Playwright E2E。

验收：

- 新机器按 README 可一次启动。
- `docker compose up` 后前后端均可访问。
- 浏览器 E2E 覆盖登录、上传、审查、风险、审批、问答。

## 5. 优先级排序

| 优先级 | 工作项 | 原因 |
| --- | --- | --- |
| P0 | API 契约对齐 | 直接影响前端可用性 |
| P0 | 生产模式 smoke | 验证生产 JWT/CORS/mock 策略真实可用 |
| P0 | 合同上传/下载权限收紧 | 防止越权上传与文件泄露 |
| P0 | OnlyOffice callback 安全 | 防止 SSRF 与非法写回 |
| P0 | 写接口租户校验 | 防止跨租户修改 |
| P0 | RBAC 权限点与生产鉴权 | 防止越权访问 |
| P1 | 真实运维指标 | 生产可观测基础 |
| P1 | PDF 报告与标注闭环 | 合同审查交付价值 |
| P1 | 持久任务队列增强 | AI 审查稳定性 |
| P1 | 文档编辑闭环 | 合同审查产品核心价值 |
| P2 | Milvus + embedding + rerank 生产验收 | 提升 RAG 质量 |
| P2 | datetime timezone-aware 改造 | 清理 Python 3.13 技术债 |
| P3 | Playwright E2E | 回归稳定性 |

## 6. 建议近期迭代清单

### 迭代 1

- 修复所有前端可见接口契约问题。
- 补 `/knowledge/list` 分页字段。
- 补 `/templates` CRUD。
- 补 `/risk-control/dashboard` 指标字段。
- 增加 API smoke test 脚本。

### 迭代 2

- 拆分 `misc.py`。
- 建立 service 层。
- 整理 `main.py` 路由注册。
- 补领域测试。

### 迭代 3

- 初始化 Alembic。
- 建立数据库 baseline。
- Docker 启动加入 migration。

### 迭代 4

- 持久化分析任务。
- 系统任务支持执行、重试、取消。
- Socket 进度与任务状态对齐。

### 迭代 5

- 文档编辑真实落盘。
- 版本 diff。
- 报告导出。

### 迭代 6（已推进）

- 生产安全配置：
  - `.env.example`、Docker Compose、README 明确开发/生产配置。
  - 生产环境默认 `JWT_AUTH_ENABLED=true`。
  - CORS 改为配置化白名单。
  - 生产环境禁止仅凭 `X-User-ID` 通过鉴权。
- 历史 PostgreSQL 适配 migration 工程化：
  - 将 `ensure_schema()` 中的表结构补列逻辑迁移为 Alembic migration。
  - 启动时保留检查和告警，避免长期自动改表。
  - 更新 `/system/migrations/status` 文案，说明当前库是PostgreSQL 业务库版本治理状态。
- 审计中间件：
  - 对 POST/PUT/PATCH/DELETE 自动写入 `audit_logs`。
  - 记录 user_id、tenant_id、role、path、method、status、requestId、耗时。
  - 系统指标接入审计统计。

### 迭代 7

- Celery/RQ 或 DB worker 化分析任务。
- LLM 调用日志、token、耗时、错误追踪。
- 生产环境禁用静默 mock。

### 迭代 8

- Milvus 真写入、真检索。
- 知识库重建任务可追踪。
- 引用依据可追溯。

### 迭代 9（已完成主体）

- ~~安全边界收紧~~：
  - ~~`POST /api/contracts/upload` 使用 `require_principal`，归属来自 principal；伪造表单 `userId` 返回 403。~~
  - ~~`GET /api/contracts/file/{document_key}`：签名 token 或 principal + tenant/owner/role。~~
  - ~~`POST /api/contracts/onlyoffice/callback`：JWT 校验 + 回调 URL 白名单（SSRF 防护）。~~
  - ~~`business` / `risk_control` / `standards` / `templates` / `system_jobs` 写接口补 `require_tenant_row`。~~
  - ~~系统存储接口 `system:read`，响应隐藏本地 `storage_path`。~~
  - ~~生产启动 `validate_production_secrets`；`knowledge/laws/sync` 路径 jail + `knowledge:write`。~~
  - ~~单测 `test_iter9b_security_boundary.py`（9 cases）。~~
- ~~生产模式 smoke~~：`scripts/smoke_prod_api.py` + JWT/mock 单测。
- ~~真实运维指标~~：psutil CPU/RSS/uptime；health/config-check 统一 vector 状态。
- ~~PDF 与文档输出闭环~~：reportlab 审查报告/标注 PDF。
- ~~完整 RBAC~~：`role_permissions` + `require_permission`。
- E2E（下一轮）：
  - Playwright 覆盖登录、上传、审查、风险、审批、问答、设置页。

### 迭代 10（已完成主体）

- ~~登录失败锁定 / IP 限流 / 生产禁止默认弱口令~~（`login_guard` + `change-password` + bootstrap）。
- ~~清理业务代码 `datetime.utcnow()`~~（统一 `app.utils.dt.utc_now`）。
- ~~分组审查 / 增量审查~~（真实 group_id 绑定、组分析入队、版本 diff 增量审查）。
- E2E / 真实 Embedding（下一轮）：
  - Playwright 主链路。
  - 真实 Embedding Key + Milvus 端到端检索验收。

### 迭代 11（已完成主体）

- ~~风控规则评估加深~~（`app/services/risk_engine.py` + 默认规则 + assess 落库 detail）。
- ~~前端端到端验收脚手架~~（`frontend/e2e/smoke.spec.js`）。
- ~~Embedding/Milvus 验收脚本~~（`backend/scripts/check_embedding_milvus.py`；无 Key → keyword_fallback）。

### 迭代 12（已完成主体）

- ~~扩展深链路验收~~：`smoke_deep_flow.py` + Playwright `deep-flow.spec.js`。
- ~~PostgreSQL 适配补齐~~：`d4e5f6a7b8c9` / `e5f6a7b8c9d0`；审批 snapshot/metadata JSONB；job_id UUID。
- Embedding 真向量：脚本就绪，仍待配置 Key。

### 迭代 13（已完成主体）

- ~~Playwright 扩展到风险页/审批页可见~~（`deep-flow.spec.js` UI + API 轮询）。
- ~~登录算术验证码~~（`/auth/captcha` + 生产默认开启；`test_iter13_captcha_prod.py`）。
- ~~以独立生产配置启动后端，真实跑通 `scripts/smoke_prod_api.py`~~（`:3001` + 强 secret + BOOTSTRAP + captcha → `ok: true`）。
- 配置真实 **`EMBEDDING_API_KEY`**，跑通 `check_embedding_milvus.py`（mode=vector；**当前无 Key → keyword_fallback，非失败**）。

### 迭代 14（P0 已完成）

- ~~Docker Compose 生产默认值收口~~（无弱 JWT 默认；`ONLYOFFICE_JWT_SECRET`；`.env.production.example`）。
- ~~Socket.IO 安全收口~~（`cors_origin_list`；JWT 握手；`join-contract` + `can_access_contract`）。
- ~~审批权限细化~~（assignee/role 过滤 + 单测 `test_iter14_approvals_rbac.py`）。
- ~~知识库写 RBAC~~（`knowledge:write` / `vector-status` → `knowledge:read`；删除限 `tenant_id`）。
- ~~文件上传安全~~（`MAX_UPLOAD_MB`、魔数、失败清理；`test_iter14_upload_security.py`）。
- ~~OnlyOffice SSRF 收紧~~（显式主机+端口；`download_onlyoffice_callback_file`）。

P1 企业增强：

- 结构化日志：
  - 用 `logging` 替换生产路径中的 `print`，统一 request_id、tenant_id、user_id、path、status、elapsed_ms。
  - 日志脱敏 Authorization、refreshToken、password、secret、API key。
  - ~~FastAPI lifespan 替换 `@app.on_event("startup")`~~（已改 `lifespan`）。
- 后台任务企业化：
  - 当前线程 worker 可用，但生产建议用 DB worker loop 或 Celery/RQ；至少补任务并发上限、超时、重试次数、失败原因分类。
  - ~~`tenant_id` 不应在 `create_analysis_job` 中固定为 `default`~~（已取自合同 `tenant_id`）。
- 数据迁移/部署：
  - 生产禁止 `ensure_schema` 自动改表；保留只读检查，所有结构变化走 Alembic。
  - `docker-compose.yml` 明确 `VECTOR_STORE=milvus` / `local` 两套配置，不要默认写成 local 但文档又要求 Milvus。
  - ~~增加 `/system/readiness` 与 `/system/liveness`~~（已加；readiness 查 DB/向量/LLM/Embedding 配置）。
- 前端鉴权与安全：
  - 前端仍把 token 放 `localStorage`，企业部署建议改 HttpOnly Cookie 或至少补 XSS 风险治理、CSP、依赖升级策略。
  - ~~SSE / fetch / Socket 调用统一带 Authorization~~（审查 Socket + QA stream 已带 JWT；其余页面可继续收口）。
- E2E 验收加深：
  - Playwright 覆盖真实页面断言：风险列表出现、审批任务只对处理人可见、非处理人操作失败、知识库写权限失败提示、设置页生产配置状态。

P2 可选能力：

- ~~登录验证码~~（已做算术验证码）；MFA / 二次确认仍可选。
- 文件病毒扫描、敏感词/DLP 扫描、对象存储生命周期策略。
- 法规版本更新源接入与定时同步。
- 企业级可观测性：Prometheus 指标、OpenTelemetry trace、集中日志面板。

### 迭代 15（企业级 AI 架构统一：LangChain + BGE）

架构决策：

- 后端技术栈必须采用企业主流可维护方案，禁止把模型直接塞进业务进程或引入冷门自研式组件。
- LLM 调用统一走 LangChain：
  - 业务代码禁止直接散落 OpenAI SDK 调用。
  - 统一入口保留在 `app/services/llm/chat.py`。
  - 标准链路为 `ChatPromptTemplate -> ChatOpenAI/OpenAI-compatible ChatModel -> JSON/Pydantic OutputParser -> llm_call_logs`。
  - LangGraph 只负责 AI 审查流程编排，不直接承载业务落库、审批、状态机决策。
- 向量化统一走 BGE：
  - 默认 Embedding provider：`bge-service`。
  - 默认 Embedding 模型：`BAAI/bge-m3`。
  - 默认维度：`1024`。
  - 接入方式：Xinference / vLLM / HuggingFace TEI 等企业常见推理服务暴露 OpenAI-compatible `/v1/embeddings`，后端通过 `EMBEDDING_BASE_URL` 调用。
  - 不在 FastAPI 主进程内直接加载 PyTorch 大模型，避免 API 服务与模型推理资源耦合。
- Rerank 统一预留 BGE Reranker：
  - 默认 Rerank provider：`bge-reranker`。
  - 默认模型：`BAAI/bge-reranker-v2-m3`。
  - RAG 链路目标为 `BGE Embedding -> Milvus topK 召回 -> BGE Rerank -> LLM 引用生成`。
- 任务执行采用企业主流异步架构：
  - 生产推荐 Celery + Redis。
  - 当前 DB Worker/线程模式仅作为本地低并发模式。
- 可观测性采用企业主流方案：
  - 结构化日志。
  - OpenTelemetry Trace。
  - Prometheus Metrics。

已完成：

- `backend/app/config.py` 默认 Embedding：`EMBEDDING_PROVIDER=bge-service`、`EMBEDDING_MODEL=BAAI/bge-m3`（本地联调可用 `bge-m3`）。
- `RERANK_MODEL` 默认云端名 `BAAI/bge-reranker-v2-m3`；本机权重名 `bge-reranker-large`（`.env.example` 已按本机路径写）。
- `/system/health` / vector status 可返回 embedding provider/model。
- `scripts/check_embedding_milvus.py` 文案切换为 BGE 验收口径。
- `README.md` / `AI_CORE_ARCHITECTURE.md` 同步 LangChain + BGE，并写明本机模型目录。
- **本地服务脚本**：`scripts/serve_local_bge.py`、`scripts/start_local_bge.ps1`（加载 `2-rag项目\models\bge-m3`）。

待完成：

- ~~拉起本地 BGE `:8001` + `check_embedding_milvus.py` → `mode=vector`~~（CUDA 已验收，searchHits=5）。
- 将 `call_json_llm` 进一步升级为 `ChatPromptTemplate + JsonOutputParser/PydanticOutputParser` + 模板 ID。
- 实现业务侧 Rerank 客户端（超时/重试/降级），对接本地 `/v1/rerank`。
- 补充 Xinference / vLLM / TEI 生产部署说明（CPU/GPU）。
- 生产任务升级 Celery + Redis，保留 DB Worker fallback。
- OpenTelemetry + Prometheus 指标。
- RAG 质量评估集（条款/法规/标准条款；Rerank 前后对比）。

## 7. 当前已知遗留问题

- ~~合同上传仍信任表单 `userId`~~（已改 principal；伪造 userId → 403）。
- ~~合同文件下载缺权限校验~~（签名 token 或 principal+tenant/owner）。
- ~~OnlyOffice callback 缺 JWT/URL 白名单~~（已校验；非法 URL → error=1）。
- ~~写接口跨租户 `db.get()`~~（已补 `require_tenant_row`）。
- ~~系统存储接口缺鉴权/暴露路径~~（`system:read` + 隐藏 `storage_path`）。
- ~~`knowledge/laws/sync` 任意路径读~~（uploads/data jail + `knowledge:write`）。
- ~~生产弱 secret 未拦启动~~（`validate_production_secrets`）。
- ~~默认 admin 弱口令~~（生产禁止；开发仍支持；支持 `BOOTSTRAP_ADMIN_PASSWORD` / `change-password`）。
- ~~登录失败锁定、IP 限流~~（已落地；验证码仍可选增强）。
- ~~生产鉴权尚未开启~~（已支持：生产强制 JWT + 禁止仅凭 X-User-ID；本地演示仍可用 `JWT_AUTH_ENABLED=false`）。
- ~~CORS 仍为全开放~~（已改为 `CORS_ORIGINS` 配置化；生产拒绝 `*`）。
- ~~历史 PostgreSQL 表结构补列仍在 ensure_schema~~（已沉淀 migration `a1c2e3d4f5b6`；生产启动仅检查告警）。
- ~~审计日志缺自动写入中间件~~（写操作审计中间件已接入 metrics）。
- ~~LLM/Embedding 仍存在开发 mock 回退，生产策略未完全分离~~（生产默认禁用；开发可 mock；失败写 llm_call_logs）。
- ~~Celery/RQ 任务队列尚未启用~~（已用 DB worker 锁超时回收 + 线程执行；Celery 仍可选）。
- ~~Milvus 尚未真正作为主检索链路~~（`VECTOR_STORE=milvus` 时走真检索；无 Embedding Key 时回退本地关键词）。
- ~~生产模式 smoke 未对真实 production 进程验收~~（已在 `:3001` 独立进程通过；开发 `:3000` 跑 prod smoke 仍会失败，属预期）。
- ~~权限点没有持久化 / 完整 RBAC 装饰器仍待做~~（`role_permissions` + `require_permission`）。
- ~~PDF 标注仍偏占位 / PDF 报告 placeholder~~（reportlab 真实 PDF）。
- ~~系统指标内存字段仍偏简化 / health vector 不统一~~（psutil + get_vector_status）。
- ~~真实 Milvus + 本地 BGE 端到端验收~~（CUDA `:8001` + `mode=vector` + searchHits=5 已通过）。
- ~~多合同分组审查仍偏占位~~（group_id 绑定 + 批量分析/导出）。
- ~~增量审查仍偏占位~~（版本 diff + highlights）。
- ~~风控规则评估逻辑较浅~~（规则引擎 + 默认种子 + 风险项加权）。
- ~~业务代码 `datetime.utcnow()` deprecation~~（已替换；个别测试若残留可再清）。
- ~~Playwright E2E 脚手架~~（smoke + deep-flow；审查完成后页面断言可再加深）。
- ~~Docker Compose 生产弱 secret 默认~~（Iter 14 已强制 `.env` 注入）。
- ~~Socket.IO CORS/房间未鉴权~~（Iter 14 已收口）。
- ~~审批 task/instance 权限偏粗~~（Iter 14 已细化）。
- ~~知识库写接口权限不统一~~（Iter 14 已统一 RBAC + tenant 删除）。
- ~~文件上传缺大小/魔数校验~~（Iter 14 已补）。
- ~~OnlyOffice 回调白名单偏宽~~（Iter 14 显式配置 + 下载限制）。
- ~~业务运营 ORM 与 PostgreSQL 列不一致导致 500~~（已对齐 applications/counterparties/obligations/notifications）。
- 后台分析任务仍为本进程线程模型，虽然已有 DB 状态与超时回收，但生产并发、重试、隔离、限流能力不足；建议 worker 化或至少补并发上限。
- 生产日志仍大量使用 `print`，缺结构化日志、敏感字段脱敏、日志级别与集中采集规范。
- 前端 token 存储在 `localStorage`，企业部署需评估 XSS 风险；审查 Socket / QA stream 已带 JWT，其余页面可继续收口。
- ~~FastAPI `@app.on_event("startup")` deprecation~~（已迁移 `lifespan`）。

## 8. 验收基线

后续每次修复至少运行：

```bash
cd backend
pytest -q
```

建议新增：

```bash
python scripts/smoke_api.py
python scripts/smoke_deep_flow.py
python scripts/check_embedding_milvus.py
docker compose build frontend
```

当前已验证：

```bash
pytest -q
# 61 passed

python scripts/smoke_api.py
# ok: true

# 生产独立进程 :3001
python scripts/smoke_prod_api.py http://127.0.0.1:3001
# ok: true
```

本地 BGE + Milvus 验收：

```bash
powershell -ExecutionPolicy Bypass -File scripts\start_local_bge.ps1
# 另开终端：
python scripts/check_embedding_milvus.py
# 期望 mode=vector
```

最低验收：

- 后端健康检查通过。
- 前端登录成功。
- 合同上传、预分析、审查、风险同步、审批流通过。
- 智能问答可正常回答。
- 设置页无接口失败提示。
- 浏览器控制台无新增 error。


