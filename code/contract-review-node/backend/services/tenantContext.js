/**
 * @file services/tenantContext.js
 * @brief 租户上下文工具，统一解析与校验请求所属租户。
 */
const db = require('../database');

const DEFAULT_TENANT_ID = process.env.DEFAULT_TENANT_ID || 'default';
const SYSTEM_TENANT_ID = 'system';

const normalizeTenantId = (value) => {
    const tenantId = String(value || '').trim();
    if (!tenantId) return DEFAULT_TENANT_ID;
    if (!/^[a-zA-Z0-9_-]{1,64}$/.test(tenantId)) {
        throw new Error('INVALID_TENANT_ID');
    }
    return tenantId;
};

const getRequestTenantId = (req) => normalizeTenantId(
    req.principal?.tenantId
    || req.header?.('X-Tenant-ID')
    || req.body?.tenantId
    || req.query?.tenantId
    || DEFAULT_TENANT_ID,
);

const getUserTenantId = async (userId) => {
    if (!userId) return DEFAULT_TENANT_ID;
    const user = await db('users').where({ id: userId }).first('tenant_id');
    return normalizeTenantId(user?.tenant_id || DEFAULT_TENANT_ID);
};

const requireTenant = (req, res, next) => {
    try {
        req.tenantId = getRequestTenantId(req);
        return next();
    } catch (error) {
        return res.status(400).json({ error: '租户标识不合法。', code: 'INVALID_TENANT_ID' });
    }
};

const applyTenantScope = (query, tenantId, {
    column = 'tenant_id',
    includeSystem = false,
    includePublic = false,
    publicColumn = 'owner_type',
} = {}) => {
    const normalized = normalizeTenantId(tenantId);
    query.where((builder) => {
        builder.where(column, normalized);
        if (includeSystem) builder.orWhere(column, SYSTEM_TENANT_ID);
        if (includePublic) builder.orWhere(publicColumn, 'public');
    });
    return query;
};

module.exports = {
    DEFAULT_TENANT_ID,
    SYSTEM_TENANT_ID,
    normalizeTenantId,
    getRequestTenantId,
    getUserTenantId,
    requireTenant,
    applyTenantScope,
};
