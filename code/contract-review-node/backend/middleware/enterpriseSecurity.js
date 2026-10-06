/**
 * @file middleware/enterpriseSecurity.js
 * @brief 企业级请求上下文、认证兼容层与基础安全响应头。
 */
const crypto = require('crypto');
const jwt = require('jsonwebtoken');
const db = require('../database');
const { normalizeTenantId, DEFAULT_TENANT_ID } = require('../services/tenantContext');

const JWT_AUTH_ENABLED = String(process.env.JWT_AUTH_ENABLED || '').toLowerCase() === 'true';
const JWT_SECRET = process.env.JWT_SECRET || process.env.ONLYOFFICE_JWT_SECRET || 'contract-review-local-dev-secret';

const attachSecurityHeaders = (req, res, next) => {
    res.setHeader('X-Content-Type-Options', 'nosniff');
    res.setHeader('X-Frame-Options', 'SAMEORIGIN');
    res.setHeader('Referrer-Policy', 'no-referrer');
    res.setHeader('Permissions-Policy', 'camera=(), microphone=(), geolocation=()');
    res.setHeader('Content-Security-Policy', process.env.CONTENT_SECURITY_POLICY || "default-src 'self'; frame-ancestors 'self'; object-src 'none'; base-uri 'self'");
    if (req.secure || String(process.env.ENABLE_HSTS || '').toLowerCase() === 'true') {
        res.setHeader('Strict-Transport-Security', 'max-age=31536000; includeSubDomains');
    }
    next();
};

const attachRequestContext = async (req, res, next) => {
    req.id = req.header('X-Request-ID') || crypto.randomUUID();
    res.setHeader('X-Request-ID', req.id);

    const auth = req.header('Authorization') || '';
    const bearer = auth.startsWith('Bearer ') ? auth.slice(7).trim() : '';
    if (bearer && JWT_SECRET) {
        try {
            const payload = jwt.verify(bearer, JWT_SECRET);
            req.principal = {
                userId: Number(payload.sub || payload.userId) || null,
                tenantId: normalizeTenantId(payload.tenantId || payload.tenant_id || DEFAULT_TENANT_ID),
                departmentId: Number(payload.departmentId || payload.department_id) || null,
                role: payload.role || 'reviewer',
                authType: 'jwt',
            };
            return next();
        } catch (error) {
            if (JWT_AUTH_ENABLED) {
                return res.status(401).json({ error: 'Invalid or expired access token.' });
            }
        }
    }

    const rawUserId = req.header('X-User-ID') || req.body?.userId || req.query?.userId;
    const userId = Number(rawUserId);
    if (Number.isInteger(userId) && userId > 0) {
        let user = null;
        try {
            user = await db('users').where({ id: userId }).first();
        } catch (error) {
            user = null;
        }
        req.principal = {
            userId,
            tenantId: normalizeTenantId(user?.tenant_id || req.header('X-Tenant-ID') || DEFAULT_TENANT_ID),
            departmentId: user?.department_id || null,
            role: user?.role || 'reviewer',
            status: user?.status || 'active',
            authType: 'legacy',
        };
    } else {
        req.principal = {
            userId: null,
            tenantId: normalizeTenantId(req.header('X-Tenant-ID') || DEFAULT_TENANT_ID),
            role: 'anonymous',
            authType: 'anonymous',
        };
    }

    if (JWT_AUTH_ENABLED && req.path.startsWith('/api/') && !req.path.startsWith('/api/users/identify')) {
        return res.status(401).json({ error: 'Bearer token is required.' });
    }
    next();
};

const requireRole = (...roles) => (req, res, next) => {
    const role = req.principal?.role || 'anonymous';
    if (!roles.includes(role)) {
        return res.status(403).json({ error: 'Insufficient role permission.' });
    }
    next();
};

module.exports = {
    attachSecurityHeaders,
    attachRequestContext,
    requireRole,
};
