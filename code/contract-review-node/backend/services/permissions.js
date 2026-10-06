/**
 * @file services/permissions.js
 * @brief 企业 RBAC 权限点与 Express 中间件。
 */

const db = require('../database');

const ROLE_PERMISSIONS = {
    admin: ['*'],
    legal_manager: [
        'template:read', 'template:write',
        'knowledge:read', 'knowledge:write', 'knowledge:rebuild',
        'risk:read', 'risk:assess', 'risk:rule:write', 'risk:exception:approve',
        'approval:manage',
        'organization:read', 'organization:write',
    ],
    risk_manager: [
        'knowledge:read',
        'risk:read', 'risk:assess', 'risk:rule:write', 'risk:exception:approve',
    ],
    reviewer: [
        'template:read',
        'knowledge:read',
        'risk:read', 'risk:assess', 'risk:exception:apply',
    ],
    business_user: [
        'template:read',
        'knowledge:read',
        'risk:read', 'risk:exception:apply',
    ],
    anonymous: [],
};

const parsePermissions = (raw, fallback = []) => {
    if (Array.isArray(raw)) return raw;
    if (raw == null) return fallback;
    try {
        const parsed = JSON.parse(raw);
        return Array.isArray(parsed) ? parsed : fallback;
    } catch {
        return fallback;
    }
};

const listKnownPermissions = () => Array.from(new Set(
    Object.values(ROLE_PERMISSIONS).flat().filter((permission) => permission !== '*'),
)).sort();

const hasPermission = (role, permission) => {
    const permissions = ROLE_PERMISSIONS[role || 'anonymous'] || [];
    return permissions.includes('*') || permissions.includes(permission);
};

const resolveRolePermissions = async (tenantId, role) => {
    const fallback = ROLE_PERMISSIONS[role || 'anonymous'] || [];
    if (!tenantId || role === 'admin') return fallback;
    const row = await db('role_permissions').where({ tenant_id: tenantId, role }).first().catch(() => null);
    return row ? parsePermissions(row.permissions, fallback) : fallback;
};

const hasPermissionForTenant = async (tenantId, role, permission) => {
    const permissions = await resolveRolePermissions(tenantId, role || 'anonymous');
    return permissions.includes('*') || permissions.includes(permission);
};

const requirePermission = (permission) => async (req, res, next) => {
    const role = req.principal?.role || 'anonymous';
    const tenantId = req.principal?.tenantId || req.header('X-Tenant-ID') || 'default';
    if (!(await hasPermissionForTenant(tenantId, role, permission))) {
        return res.status(403).json({
            error: '权限不足。',
            code: 'FORBIDDEN_PERMISSION',
            required_permission: permission,
        });
    }
    return next();
};

const listRolePermissions = async (tenantId = 'default') => {
    const overrides = await db('role_permissions').where({ tenant_id: tenantId }).catch(() => []);
    const byRole = new Map(overrides.map((row) => [row.role, parsePermissions(row.permissions)]));
    return Object.entries(ROLE_PERMISSIONS).map(([role, permissions]) => ({
        role,
        permissions: byRole.get(role) || permissions,
        inherited: !byRole.has(role),
    }));
};

module.exports = {
    ROLE_PERMISSIONS,
    hasPermission,
    hasPermissionForTenant,
    requirePermission,
    listKnownPermissions,
    listRolePermissions,
};
