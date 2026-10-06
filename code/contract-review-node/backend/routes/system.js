/**
 * @file routes/system.js
 * @brief 系统健康检查与后台任务状态接口。
 */
const express = require('express');
const { execFile } = require('child_process');
const path = require('path');
const { promisify } = require('util');
const db = require('../database');
const { getRequestTenantId } = require('../services/tenantContext');
const { requirePermission } = require('../services/permissions');
const { checkStorageHealth, isMinioEnabled, presignedGetUrl, statObject } = require('../services/objectStorage');
const { cancelJob, enqueueJob, retryJob } = require('../services/jobQueue');
const { getRequestUserId } = require('../services/contractAnalysis/auth');

const router = express.Router();
const execFileAsync = promisify(execFile);

const firstCount = async (query) => {
    const value = await query;
    const row = Array.isArray(value) ? value[0] : value;
    return Number(row?.count || row?.total || 0);
};

const groupedCounts = async (query, key = 'status') => {
    const rows = await query;
    return rows.reduce((acc, row) => {
        acc[row[key] || 'unknown'] = Number(row.count || 0);
        return acc;
    }, {});
};

const safeJson = (value, fallback = {}) => {
    if (!value) return fallback;
    if (typeof value === 'object') return value;
    try {
        return JSON.parse(value);
    } catch {
        return fallback;
    }
};

const upsertAlert = async ({ tenantId, level = 'warning', type, title, message, source = 'system', metadata = {} }) => {
    const existing = await db('monitor_alerts').where({ tenant_id: tenantId, type, status: 'open' }).first().catch(() => null);
    const payload = {
        level,
        title,
        message,
        source,
        metadata: JSON.stringify(metadata),
        updated_at: db.fn.now(),
    };
    if (existing) {
        await db('monitor_alerts').where({ id: existing.id }).update(payload);
        return { ...existing, ...payload };
    }
    const [created] = await db('monitor_alerts').insert({
        tenant_id: tenantId,
        type,
        status: 'open',
        triggered_at: db.fn.now(),
        ...payload,
    }).returning('*');
    return created;
};

const evaluateAlerts = async (tenantId) => {
    const since24h = new Date(Date.now() - 24 * 60 * 60 * 1000);
    const staleLock = new Date(Date.now() - 30 * 60 * 1000);
    const [failedJobs, stuckJobs, audit24h, auditErrors24h, openCriticalRisks, llm24h, llmFailures24h] = await Promise.all([
        firstCount(db('system_jobs').where({ tenant_id: tenantId, status: 'failed' }).count({ count: '*' })),
        firstCount(db('system_jobs').where({ tenant_id: tenantId, status: 'running' }).where('locked_at', '<', staleLock).count({ count: '*' })),
        firstCount(db('audit_logs').where({ tenant_id: tenantId }).where('created_at', '>=', since24h).count({ count: '*' })),
        firstCount(db('audit_logs').where({ tenant_id: tenantId }).where('created_at', '>=', since24h).whereRaw("(metadata->>'status_code')::int >= 400").count({ count: '*' })),
        firstCount(db('contract_risk_items').where({ tenant_id: tenantId, status: 'open' }).whereIn('severity', ['高', 'critical', 'high']).count({ count: '*' }).catch(() => [{ count: 0 }])),
        firstCount(db('llm_call_logs').where({ tenant_id: tenantId }).where('created_at', '>=', since24h).count({ count: '*' }).catch(() => [{ count: 0 }])),
        firstCount(db('llm_call_logs').where({ tenant_id: tenantId, status: 'failed' }).where('created_at', '>=', since24h).count({ count: '*' }).catch(() => [{ count: 0 }])),
    ]);
    const created = [];
    if (failedJobs > 0) created.push(await upsertAlert({ tenantId, level: 'critical', type: 'job_failed', title: '后台任务失败', message: `当前存在 ${failedJobs} 个失败任务，需要重试或排查。`, source: 'job_queue', metadata: { failedJobs } }));
    if (stuckJobs > 0) created.push(await upsertAlert({ tenantId, level: 'critical', type: 'job_stuck', title: '后台任务疑似卡住', message: `${stuckJobs} 个运行中任务超过 30 分钟未释放锁。`, source: 'job_queue', metadata: { stuckJobs } }));
    const auditErrorRate = audit24h ? auditErrors24h / audit24h : 0;
    if (auditErrorRate >= 0.05) created.push(await upsertAlert({ tenantId, level: 'warning', type: 'audit_error_rate_high', title: 'API 错误率偏高', message: `近 24 小时审计错误率 ${Math.round(auditErrorRate * 100)}%。`, source: 'audit', metadata: { audit24h, auditErrors24h, auditErrorRate } }));
    const llmFailureRate = llm24h ? llmFailures24h / llm24h : 0;
    if (llmFailureRate >= 0.05) created.push(await upsertAlert({ tenantId, level: 'warning', type: 'llm_failure_rate_high', title: '大模型调用失败率偏高', message: `近 24 小时 LLM 失败率 ${Math.round(llmFailureRate * 100)}%。`, source: 'llm', metadata: { llm24h, llmFailures24h, llmFailureRate } }));
    if (openCriticalRisks > 0) created.push(await upsertAlert({ tenantId, level: 'warning', type: 'open_high_risks', title: '高风险合同事项未关闭', message: `当前存在 ${openCriticalRisks} 个高风险事项未处理。`, source: 'risk', metadata: { openCriticalRisks } }));
    return created.filter(Boolean);
};

const getPoolStats = () => {
    const pool = db.client?.pool;
    return {
        min: Number(process.env.DB_POOL_MIN || 0),
        max: Number(process.env.DB_POOL_MAX || 10),
        used: typeof pool?.numUsed === 'function' ? pool.numUsed() : null,
        free: typeof pool?.numFree === 'function' ? pool.numFree() : null,
        pending_acquires: typeof pool?.numPendingAcquires === 'function' ? pool.numPendingAcquires() : null,
        pending_creates: typeof pool?.numPendingCreates === 'function' ? pool.numPendingCreates() : null,
    };
};

router.get('/health', async (req, res) => {
    const checks = { api: 'ok', database: 'unknown', object_storage: 'unknown' };
    try {
        await db.raw('select 1');
        checks.database = 'ok';
    } catch (error) {
        checks.database = 'error';
        checks.database_error = error.message;
    }
    try {
        const storage = await checkStorageHealth();
        checks.object_storage = storage.status;
        checks.object_storage_provider = storage.provider;
        if (storage.bucket) checks.object_storage_bucket = storage.bucket;
    } catch (error) {
        checks.object_storage = isMinioEnabled() ? 'error' : 'ok';
        checks.object_storage_error = error.message;
    }
    const ok = Object.entries(checks)
        .filter(([key]) => !key.endsWith('_provider') && !key.endsWith('_bucket') && !key.endsWith('_error'))
        .every(([, value]) => value === 'ok');
    res.status(ok ? 200 : 503).json({
        status: ok ? 'ok' : 'degraded',
        timestamp: new Date().toISOString(),
        checks,
    });
});

router.get('/migrations/status', requirePermission('organization:read'), async (req, res) => {
    const completed = await db('knex_migrations')
        .select('name', 'batch', 'migration_time')
        .orderBy('migration_time', 'desc')
        .catch(() => []);
    const lock = await db('knex_migrations_lock').first().catch(() => null);
    res.json({
        completed,
        pending: [],
        locked: Boolean(lock?.is_locked),
        source: 'knex_migrations',
    });
});

router.get('/config-check', requirePermission('organization:read'), async (req, res) => {
    try {
        const script = path.join(__dirname, '..', 'scripts', 'check-production-config.js');
        const result = await execFileAsync(process.execPath, [script], {
            cwd: path.join(__dirname, '..'),
            timeout: 10_000,
            env: { ...process.env, JWT_AUTH_ENABLED: process.env.JWT_AUTH_ENABLED || 'true' },
        });
        res.json({
            status: 'passed',
            stdout: result.stdout,
            stderr: result.stderr,
        });
    } catch (error) {
        res.status(200).json({
            status: 'failed',
            stdout: error.stdout || '',
            stderr: error.stderr || error.message,
        });
    }
});

router.get('/metrics', requirePermission('organization:read'), async (req, res) => {
    const tenantId = getRequestTenantId(req);
    const since24h = new Date(Date.now() - 24 * 60 * 60 * 1000);
    const [
        contractTotal,
        contract24h,
        userTotal,
        approvalPending,
        openRisks,
        jobsByStatus,
        analysisJobsByStatus,
        audit24h,
        auditErrors24h,
        openAlerts,
        llm24h,
        llmFailures24h,
        llmTokens24h,
        llmAvgLatency,
        recentJobs,
        recentAuditErrors,
        recentLlmFailures,
    ] = await Promise.all([
        firstCount(db('contracts').where({ tenant_id: tenantId }).count({ count: '*' })),
        firstCount(db('contracts').where({ tenant_id: tenantId }).where('created_at', '>=', since24h).count({ count: '*' })),
        firstCount(db('users').where({ tenant_id: tenantId }).count({ count: '*' })),
        firstCount(db('approval_tasks').where({ tenant_id: tenantId, status: 'pending' }).count({ count: '*' })),
        firstCount(db('contract_risk_items').where({ tenant_id: tenantId, status: 'open' }).count({ count: '*' }).catch(() => [{ count: 0 }])),
        groupedCounts(db('system_jobs').where({ tenant_id: tenantId }).groupBy('status').select('status').count({ count: '*' })),
        groupedCounts(db('analysis_jobs').where({ tenant_id: tenantId }).groupBy('status').select('status').count({ count: '*' }).catch(() => [])),
        firstCount(db('audit_logs').where({ tenant_id: tenantId }).where('created_at', '>=', since24h).count({ count: '*' })),
        firstCount(db('audit_logs')
            .where({ tenant_id: tenantId })
            .where('created_at', '>=', since24h)
            .whereRaw("(metadata->>'status_code')::int >= 400")
            .count({ count: '*' })),
        firstCount(db('monitor_alerts').where({ tenant_id: tenantId, status: 'open' }).count({ count: '*' }).catch(() => [{ count: 0 }])),
        firstCount(db('llm_call_logs').where({ tenant_id: tenantId }).where('created_at', '>=', since24h).count({ count: '*' }).catch(() => [{ count: 0 }])),
        firstCount(db('llm_call_logs').where({ tenant_id: tenantId, status: 'failed' }).where('created_at', '>=', since24h).count({ count: '*' }).catch(() => [{ count: 0 }])),
        db('llm_call_logs').where({ tenant_id: tenantId }).where('created_at', '>=', since24h).sum({ total: 'total_tokens' }).first().catch(() => ({ total: 0 })),
        db('llm_call_logs').where({ tenant_id: tenantId }).where('created_at', '>=', since24h).avg({ total: 'latency_ms' }).first().catch(() => ({ total: 0 })),
        db('system_jobs').where({ tenant_id: tenantId }).orderBy('updated_at', 'desc').limit(8)
            .select('id', 'type', 'status', 'progress', 'attempts', 'error_message', 'updated_at'),
        db('audit_logs')
            .where({ tenant_id: tenantId })
            .where('created_at', '>=', since24h)
            .whereRaw("(metadata->>'status_code')::int >= 400")
            .orderBy('created_at', 'desc')
            .limit(8)
            .select('id', 'action', 'resource_type', 'resource_id', 'metadata', 'created_at'),
        db('llm_call_logs')
            .where({ tenant_id: tenantId, status: 'failed' })
            .where('created_at', '>=', since24h)
            .orderBy('created_at', 'desc')
            .limit(8)
            .select('id', 'feature', 'model', 'latency_ms', 'error_message', 'created_at')
            .catch(() => []),
    ]);
    const memory = process.memoryUsage();
    res.json({
        timestamp: new Date().toISOString(),
        runtime: {
            uptime_seconds: Math.round(process.uptime()),
            node_version: process.version,
            pid: process.pid,
            memory_mb: {
                rss: Math.round(memory.rss / 1024 / 1024),
                heap_used: Math.round(memory.heapUsed / 1024 / 1024),
                heap_total: Math.round(memory.heapTotal / 1024 / 1024),
            },
        },
        database: {
            pool: getPoolStats(),
        },
        business: {
            contracts_total: contractTotal,
            contracts_created_24h: contract24h,
            users_total: userTotal,
            approval_pending: approvalPending,
            open_risks: openRisks,
        },
        jobs: {
            system_by_status: jobsByStatus,
            analysis_by_status: analysisJobsByStatus,
            recent: recentJobs,
        },
        audit: {
            total_24h: audit24h,
            errors_24h: auditErrors24h,
            error_rate_24h: audit24h ? Number((auditErrors24h / audit24h).toFixed(4)) : 0,
            recent_errors: recentAuditErrors,
        },
        llm: {
            calls_24h: llm24h,
            failures_24h: llmFailures24h,
            failure_rate_24h: llm24h ? Number((llmFailures24h / llm24h).toFixed(4)) : 0,
            total_tokens_24h: Number(llmTokens24h?.total || 0),
            avg_latency_ms_24h: Math.round(Number(llmAvgLatency?.total || 0)),
            recent_failures: recentLlmFailures,
        },
        alerts: {
            open: openAlerts,
        },
    });
});

router.post('/alerts/evaluate', requirePermission('organization:write'), async (req, res) => {
    const tenantId = getRequestTenantId(req);
    const items = await evaluateAlerts(tenantId);
    res.json({ evaluated: true, created_or_updated: items.length, items });
});

router.get('/alerts', requirePermission('organization:read'), async (req, res) => {
    const rows = await db('monitor_alerts')
        .where({ tenant_id: getRequestTenantId(req) })
        .modify((query) => {
            if (req.query.status) query.where({ status: req.query.status });
        })
        .orderBy('triggered_at', 'desc')
        .limit(Math.min(Number(req.query.limit || 100), 200));
    res.json({ items: rows.map((row) => ({ ...row, metadata: safeJson(row.metadata) })) });
});

router.post('/alerts/:alertId/resolve', requirePermission('organization:write'), async (req, res) => {
    const userId = getRequestUserId(req);
    const updated = await db('monitor_alerts')
        .where({ tenant_id: getRequestTenantId(req), id: Number(req.params.alertId), status: 'open' })
        .update({
            status: 'resolved',
            resolved_at: db.fn.now(),
            resolved_by: userId,
            updated_at: db.fn.now(),
        });
    if (!updated) return res.status(404).json({ error: '告警不存在或已处理。' });
    res.json({ resolved: true });
});

router.get('/storage/objects', requirePermission('organization:read'), async (req, res) => {
    const tenantId = getRequestTenantId(req);
    const rows = await db('contracts')
        .where({ tenant_id: tenantId })
        .whereNotNull('object_key')
        .orderBy('updated_at', 'desc')
        .limit(Math.min(Number(req.query.limit || 100), 200))
        .select('id', 'original_filename', 'storage_provider', 'object_bucket', 'object_key', 'content_type', 'file_size', 'updated_at');
    res.json({ items: rows });
});

router.get('/storage/objects/:contractId/stat', requirePermission('organization:read'), async (req, res) => {
    const contract = await db('contracts')
        .where({ tenant_id: getRequestTenantId(req), id: Number(req.params.contractId) })
        .first('id', 'storage_provider', 'object_bucket', 'object_key', 'storage_path');
    if (!contract) return res.status(404).json({ error: '合同不存在。' });
    const stat = await statObject({
        provider: contract.storage_provider,
        bucket: contract.object_bucket,
        objectKey: contract.object_key,
        localPath: contract.storage_path,
    });
    res.json({ item: stat });
});

router.get('/storage/objects/:contractId/presigned-url', requirePermission('organization:read'), async (req, res) => {
    const contract = await db('contracts')
        .where({ tenant_id: getRequestTenantId(req), id: Number(req.params.contractId) })
        .first('id', 'storage_provider', 'object_bucket', 'object_key');
    if (!contract) return res.status(404).json({ error: '合同不存在。' });
    const url = await presignedGetUrl({
        provider: contract.storage_provider,
        bucket: contract.object_bucket,
        objectKey: contract.object_key,
        expiresSeconds: Math.min(Number(req.query.expires || 300), 3600),
    });
    if (!url) return res.status(400).json({ error: '当前文件不是 MinIO 对象或无法生成临时链接。' });
    res.json({ url, expires_seconds: Math.min(Number(req.query.expires || 300), 3600) });
});

router.get('/jobs', requirePermission('organization:read'), async (req, res) => {
    const tenantId = getRequestTenantId(req);
    const rows = await db('system_jobs')
        .where({ tenant_id: tenantId })
        .orderBy('created_at', 'desc')
        .limit(100);
    res.json({ items: rows });
});

router.post('/jobs', requirePermission('organization:write'), async (req, res) => {
    const tenantId = getRequestTenantId(req);
    const userId = getRequestUserId(req);
    const { type, payload, max_attempts } = req.body || {};
    const allowedTypes = new Set(['knowledge_sync', 'contract_ledger_export', 'risk_rule_refresh', 'business_reminder_scan']);
    if (!allowedTypes.has(type)) {
        return res.status(400).json({ error: '不支持的任务类型。' });
    }
    const job = await enqueueJob({
        tenantId,
        type,
        payload: payload || {},
        createdBy: userId,
        maxAttempts: max_attempts || 3,
    });
    res.status(202).json({ item: job });
});

router.post('/jobs/:jobId/retry', requirePermission('organization:write'), async (req, res) => {
    const ok = await retryJob({ tenantId: getRequestTenantId(req), jobId: Number(req.params.jobId) });
    if (!ok) return res.status(404).json({ error: '任务不存在或当前状态不可重试。' });
    res.json({ retried: true });
});

router.post('/jobs/:jobId/cancel', requirePermission('organization:write'), async (req, res) => {
    const ok = await cancelJob({ tenantId: getRequestTenantId(req), jobId: Number(req.params.jobId) });
    if (!ok) return res.status(404).json({ error: '任务不存在或当前状态不可取消。' });
    res.json({ cancelled: true });
});

module.exports = router;
