/**
 * @file index.js
 * @brief 合同审查后端应用入口,启动 Express HTTP 与 Socket.io 服务
 *
 * 核心职责：
 * - 加载并注册各业务路由(contracts/qa/users/knowledge/templates/standards)
 * - 配置 CORS、JSON 解析、静态资源(public/uploads)等中间件
 * - 建立 Socket.io 服务,支持合同分析进度实时推送与多端协作
 * - 启动时执行数据库重建与审查模板 seed 初始化
 *
 * 关键实现：
 * - 通过 app.set('io', io) 与 contractRoutes.setIoInstance(io) 将 io 注入路由
 * - Multer 错误处理中间件统一返回文件大小/格式错误的 JSON 响应
 * - startServer 串联数据库初始化、模板 seed、HTTP 监听三步流程
 *
 * 依赖关系：
 * - 上游：dotenv、express、cors、socket.io、各 routes 模块、services/reviewTemplates、database、database-check
 * - 下游：被进程启动入口调用,前端通过 HTTP/WebSocket 访问
 */

require('dotenv').config();

const express = require('express');
const cors = require('cors');
const path = require('path');
const fs = require('fs');
const contractRoutes = require('./routes/contracts');
const qaRoutes = require('./routes/qa');
const userRoutes = require('./routes/users');
const knowledgeRoutes = require('./routes/knowledge');
const templateRoutes = require('./routes/templates');
const standardRoutes = require('./routes/standards');
const approvalRoutes = require('./routes/approvals');
const riskRoutes = require('./routes/risks');
const organizationRoutes = require('./routes/organization');
const auditRoutes = require('./routes/audit');
const businessRoutes = require('./routes/business');
const riskControlRoutes = require('./routes/riskControl');
const authRoutes = require('./routes/auth');
const systemRoutes = require('./routes/system');
const { seedTemplatesIfEmpty } = require('./services/reviewTemplates');
const { seedLawsFromMarkdown, seedCasesFromJson, syncAllVectorDocuments } = require('./services/vectorStore');
const { auditMiddleware } = require('./services/auditLogger');
const { completeJob, enqueueJob, failJob, startJobWorker, updateJobProgress } = require('./services/jobQueue');
const { ensureDefaultAdmin } = require('./services/authService');
const { attachRequestContext, attachSecurityHeaders } = require('./middleware/enterpriseSecurity');
const { requireTenant } = require('./services/tenantContext');
const { rateLimit } = require('./middleware/rateLimiter');
const notFoundHandler = require('./middleware/notFoundHandler');
const errorHandler = require('./middleware/errorHandler');
const db = require('./database');
const resetAndRebuildDatabase = require('./database-check');

const http = require('http');
const { Server } = require('socket.io');

const app = express();
const server = http.createServer(app);
const io = new Server(server, {
  cors: {
    origin: "*",
    methods: ["GET", "POST"]
  }
});
const port = process.env.PORT || 3000;

// Middleware
app.use(cors());
app.use(attachSecurityHeaders);
app.use(express.json({ limit: '50mb' }));
app.use(express.urlencoded({ limit: '50mb', extended: true }));
app.use(attachRequestContext);
app.use('/api', rateLimit({
  scope: 'api',
  windowMs: Number(process.env.API_RATE_LIMIT_WINDOW_MS || 60_000),
  max: Number(process.env.API_RATE_LIMIT_MAX || 600),
}));
app.use('/api', requireTenant);
app.use(auditMiddleware);

// Socket.io logic
io.on('connection', (socket) => {
  console.log('A user connected:', socket.id);

  socket.on('join-contract', (contractId) => {
    socket.join(`contract-${contractId}`);
    console.log(`User ${socket.id} joined room: contract-${contractId}`);
    // Notify others in the room
    socket.to(`contract-${contractId}`).emit('user-joined', { userId: socket.id });
  });

  socket.on('analysis-started', (data) => {
    // data should contain contractId and perhaps user info
    socket.to(`contract-${data.contractId}`).emit('analysis-progress', { status: 'started', user: data.user });
  });

  socket.on('analysis-finished', (data) => {
    // Broadcast analysis results to everyone in the room
    io.to(`contract-${data.contractId}`).emit('analysis-complete', data.results);
  });

  socket.on('disconnect', () => {
    console.log('User disconnected:', socket.id);
  });
});

// Serve static files from the 'public' directory
const publicDir = path.join(__dirname, 'public');
if (!fs.existsSync(publicDir)) {
    fs.mkdirSync(publicDir, { recursive: true });
}
app.use(express.static(publicDir));

// Serve static files from the "uploads" directory
app.use('/api/uploads', express.static(path.join(__dirname, 'uploads')));

// Attach io to app for use in routes
app.set('io', io);
// 注入 io 实例到 contracts 路由，供后台异步分析任务推送进度
contractRoutes.setIoInstance(io);

// API Routes
app.use('/api/contracts', contractRoutes);
app.use('/api/qa', qaRoutes);
app.use('/api/users', userRoutes);
app.use('/api/auth', authRoutes);
app.use('/api/knowledge', knowledgeRoutes);
app.use('/api/templates', templateRoutes);
app.use('/api/standards', standardRoutes);
app.use('/api/approvals', approvalRoutes);
app.use('/api/risks', riskRoutes);
app.use('/api/organization', organizationRoutes);
app.use('/api/audit', auditRoutes);
app.use('/api/business', businessRoutes);
app.use('/api/risk-control', riskControlRoutes);
app.use('/api/system', systemRoutes);

app.get('/', (req, res) => {
  res.send('ContractGE Backend is running!');
});

app.use(notFoundHandler);
app.use(errorHandler);

async function startServer() {
  await resetAndRebuildDatabase();
  await ensureDefaultAdmin();
  // 启动时为空表 seed 审查模板(从 JSON 导入,标记 is_system=true,生成 embedding)
  await seedTemplatesIfEmpty();
  // seed 公共标准条款(需在 standard_clauses 表创建后执行;原 standards.js 模块加载时触发会因表未创建而失败)
  await standardRoutes.seedPublicClausesIfEmpty();
  server.listen(port, () => {
    console.log(`Backend server listening at http://localhost:${port}`);
    startJobWorker({
      handlers: {
        knowledge_sync: async (job, { updateProgress }) => {
          await updateProgress({ progress: 10, result: { step: 'laws' } });
          const lawResult = await seedLawsFromMarkdown(undefined, { skipMilvus: true });
          await updateProgress({ progress: 35, result: { lawResult } });
          const caseResult = await seedCasesFromJson(undefined, { skipMilvus: true });
          await updateProgress({ progress: 65, result: { lawResult, caseResult } });
          const syncResult = await syncAllVectorDocuments();
          return { lawResult, caseResult, syncResult };
        },
        business_reminder_scan: async (job, { updateProgress }) => {
          await updateProgress({ progress: 20, result: { step: 'scan_reminders' } });
          const stats = await businessRoutes.scanBusinessReminders({
            tenantId: job.tenant_id || job.payload?.tenantId || 'default',
            userId: job.created_by || job.payload?.userId || null,
            role: job.payload?.role || 'admin',
          });
          return { stats };
        },
      },
      intervalMs: 5000,
    });
    // 后台异步:先把法律/案例入库 PostgreSQL(skipMilvus),再全量同步 PG -> Milvus
    // 不阻塞主进程启动;前端"重建向量数据库"按钮执行同样的 PG -> Milvus 同步操作
    seedKnowledgeInBackground();
  });
}

// 后台异步导入知识库:先入 PostgreSQL(skipMilvus 跳过 Milvus 双写),再同步 PG -> Milvus
// 失败仅记录日志,不影响主进程;与前端"重建向量数据库"按钮调用同一个 syncAllVectorDocuments
async function seedKnowledgeInBackground() {
  const job = await enqueueJob({
    tenantId: 'default',
    type: 'knowledge_sync',
    payload: { source: 'startup' },
    maxAttempts: 1,
  }).catch((error) => {
    console.warn(`[Background Seed] failed to create system job: ${error.message}`);
    return null;
  });
  const log = (msg) => console.log(`[Background Seed] ${msg}`);
  log('Step 1/3: importing laws into PostgreSQL (skipMilvus)...');
  try {
    const lawResult = await seedLawsFromMarkdown(undefined, { skipMilvus: true });
    log(`Laws import finished: ${JSON.stringify(lawResult)}`);
    if (job) await updateJobProgress(job.id, { progress: 30, result: { lawResult } });
  } catch (error) {
    if (job) await failJob(job.id, error);
    console.error(`[Background Seed] Laws import failed: ${error.message}`);
    return;
  }
  log('Step 2/3: importing cases into PostgreSQL (skipMilvus)...');
  try {
    const caseResult = await seedCasesFromJson(undefined, { skipMilvus: true });
    log(`Cases import finished: ${JSON.stringify(caseResult)}`);
    if (job) await updateJobProgress(job.id, { progress: 60, result: { caseResult } });
  } catch (error) {
    if (job) await failJob(job.id, error);
    console.error(`[Background Seed] Cases import failed: ${error.message}`);
    return;
  }
  log('Step 3/3: syncing PostgreSQL -> Milvus (vector index)...');
  try {
    const syncResult = await syncAllVectorDocuments();
    log(`Milvus sync finished: ${JSON.stringify(syncResult)}`);
    if (job) await completeJob(job.id, { syncResult });
  } catch (error) {
    if (job) await failJob(job.id, error);
    console.error(`[Background Seed] Milvus sync failed: ${error.message}`);
    return;
  }
  log('Background knowledge import done.');
}

startServer();
