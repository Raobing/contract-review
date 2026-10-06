/**
 * @file services/auditLogger.js
 * @brief 企业级审计日志服务，记录合同、知识库、模板、任务等关键操作。
 */
const db = require('../database');
const { redactSensitiveObject } = require('./dataSecurity');

const pickResource = (req) => {
    if (req.params?.contractId) return { resource_type: 'contract', resource_id: String(req.params.contractId) };
    if (req.params?.id) return { resource_type: 'resource', resource_id: String(req.params.id) };
    if (req.body?.contractId) return { resource_type: 'contract', resource_id: String(req.body.contractId) };
    return { resource_type: null, resource_id: null };
};

const writeAuditLog = async ({
    tenantId = 'default',
    userId = null,
    actorRole = null,
    action,
    resourceType = null,
    resourceId = null,
    requestId = null,
    ipAddress = null,
    userAgent = null,
    metadata = {},
} = {}) => {
    if (!action) return;
    try {
        await db('audit_logs').insert({
            tenant_id: tenantId || 'default',
            user_id: userId || null,
            actor_role: actorRole || null,
            action,
            resource_type: resourceType || null,
            resource_id: resourceId || null,
            request_id: requestId || null,
            ip_address: ipAddress || null,
            user_agent: userAgent || null,
            metadata: redactSensitiveObject(metadata || {}),
        });
    } catch (error) {
        console.warn('[Audit] failed to write audit log:', error.message);
    }
};

const auditMiddleware = (req, res, next) => {
    const shouldAudit = req.path.startsWith('/api/contracts')
        || req.path.startsWith('/api/knowledge')
        || req.path.startsWith('/api/templates')
        || req.path.startsWith('/api/standards')
        || req.path.startsWith('/api/auth')
        || req.path.startsWith('/api/organization')
        || req.path.startsWith('/api/approvals')
        || req.path.startsWith('/api/risks')
        || req.path.startsWith('/api/risk-control')
        || req.path.startsWith('/api/business')
        || req.path.startsWith('/api/system');
    if (!shouldAudit) return next();

    res.on('finish', () => {
        const principal = req.principal || {};
        const resource = pickResource(req);
        writeAuditLog({
            tenantId: principal.tenantId || req.header('X-Tenant-ID') || 'default',
            userId: principal.userId || null,
            actorRole: principal.role || null,
            action: `${req.method} ${req.path}`,
            resourceType: resource.resource_type,
            resourceId: resource.resource_id,
            requestId: req.id || req.header('X-Request-ID') || null,
            ipAddress: req.ip,
            userAgent: req.header('User-Agent'),
            metadata: {
                status_code: res.statusCode,
                query: req.query || {},
            },
        });
    });
    next();
};

module.exports = {
    writeAuditLog,
    auditMiddleware,
};
