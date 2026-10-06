/**
 * @file services/jobQueue.js
 * @brief 轻量级数据库任务队列，用于企业后台任务治理。
 */
const os = require('os');
const db = require('../database');

const WORKER_ID = `${os.hostname()}-${process.pid}`;

const parseJson = (raw, fallback = {}) => {
    if (raw == null) return fallback;
    if (typeof raw === 'object') return raw;
    try { return JSON.parse(raw); } catch { return fallback; }
};

const enqueueJob = async ({ tenantId = 'default', type, payload = {}, createdBy = null, maxAttempts = 3 }) => {
    if (!type) throw new Error('JOB_TYPE_REQUIRED');
    const [job] = await db('system_jobs').insert({
        tenant_id: tenantId,
        type,
        status: 'queued',
        progress: 0,
        payload: JSON.stringify(payload || {}),
        created_by: createdBy,
        max_attempts: maxAttempts,
        queued_at: db.fn.now(),
    }).returning('*');
    return job || await db('system_jobs').where({ tenant_id: tenantId, type }).orderBy('id', 'desc').first();
};

const updateJobProgress = async (jobId, { progress, result }) => {
    const updates = { updated_at: db.fn.now() };
    if (progress != null) updates.progress = Math.max(0, Math.min(100, Number(progress)));
    if (result !== undefined) updates.result = typeof result === 'string' ? result : JSON.stringify(result);
    await db('system_jobs').where({ id: jobId }).update(updates);
};

const claimNextJob = async (types = []) => db.transaction(async (trx) => {
    const query = trx('system_jobs')
        .where({ status: 'queued' })
        .where('attempts', '<', trx.raw('max_attempts'))
        .orderBy('queued_at', 'asc')
        .forUpdate()
        .skipLocked();
    if (types.length) query.whereIn('type', types);
    const job = await query.first();
    if (!job) return null;
    await trx('system_jobs').where({ id: job.id }).update({
        status: 'running',
        attempts: Number(job.attempts || 0) + 1,
        locked_at: trx.fn.now(),
        locked_by: WORKER_ID,
        started_at: trx.fn.now(),
        updated_at: trx.fn.now(),
        error_message: null,
    });
    return { ...job, payload: parseJson(job.payload), attempts: Number(job.attempts || 0) + 1 };
});

const completeJob = async (jobId, result = {}) => {
    await db('system_jobs').where({ id: jobId }).update({
        status: 'completed',
        progress: 100,
        result: typeof result === 'string' ? result : JSON.stringify(result),
        finished_at: db.fn.now(),
        updated_at: db.fn.now(),
    });
};

const failJob = async (jobId, error) => {
    const job = await db('system_jobs').where({ id: jobId }).first();
    const attempts = Math.max(1, Number(job?.attempts || 0));
    const maxAttempts = Number(job?.max_attempts || 3);
    await db('system_jobs').where({ id: jobId }).update({
        status: attempts >= maxAttempts ? 'failed' : 'queued',
        error_message: error?.message || String(error),
        locked_at: null,
        locked_by: null,
        finished_at: attempts >= maxAttempts ? db.fn.now() : null,
        updated_at: db.fn.now(),
    });
};

const startJobWorker = ({ handlers = {}, intervalMs = 5000 } = {}) => {
    let stopped = false;
    let running = false;
    const types = Object.keys(handlers);
    const tick = async () => {
        if (stopped || running || types.length === 0) return;
        running = true;
        let job = null;
        try {
            job = await claimNextJob(types);
            if (!job) return;
            const handler = handlers[job.type];
            if (!handler) throw new Error(`No handler registered for job type ${job.type}`);
            const result = await handler(job, {
                updateProgress: (patch) => updateJobProgress(job.id, patch),
            });
            await completeJob(job.id, result || {});
        } catch (error) {
            if (job?.id) await failJob(job.id, error);
            console.error('[JobWorker] job execution failed:', error.message);
        } finally {
            running = false;
        }
    };
    const timer = setInterval(tick, intervalMs);
    tick();
    return () => {
        stopped = true;
        clearInterval(timer);
    };
};

const retryJob = async ({ tenantId, jobId }) => {
    const updated = await db('system_jobs')
        .where({ id: jobId, tenant_id: tenantId })
        .whereIn('status', ['failed', 'cancelled'])
        .update({
            status: 'queued',
            progress: 0,
            error_message: null,
            locked_at: null,
            locked_by: null,
            finished_at: null,
            updated_at: db.fn.now(),
        });
    return Boolean(updated);
};

const cancelJob = async ({ tenantId, jobId }) => {
    const updated = await db('system_jobs')
        .where({ id: jobId, tenant_id: tenantId })
        .whereIn('status', ['queued', 'running'])
        .update({
            status: 'cancelled',
            finished_at: db.fn.now(),
            updated_at: db.fn.now(),
        });
    return Boolean(updated);
};

module.exports = {
    WORKER_ID,
    enqueueJob,
    updateJobProgress,
    claimNextJob,
    completeJob,
    failJob,
    retryJob,
    cancelJob,
    startJobWorker,
};
