/**
 * @file routes/organization.js
 * @brief 企业组织与租户基础接口。
 */
const express = require('express');
const db = require('../database');
const { getRequestTenantId } = require('../services/tenantContext');
const { getRequestUserId } = require('../services/contractAnalysis/auth');
const { hashPassword, validatePasswordPolicy } = require('../services/authService');
const { ROLE_PERMISSIONS, listKnownPermissions, listRolePermissions } = require('../services/permissions');

const router = express.Router();

const requireAdmin = (req, res) => {
    const userId = getRequestUserId(req);
    if (!userId) {
        res.status(401).json({ error: 'User ID is required.' });
        return null;
    }
    const role = req.principal?.role || 'reviewer';
    if (!['admin', 'legal_manager'].includes(role)) {
        res.status(403).json({ error: '仅管理员或法务负责人可管理组织。' });
        return null;
    }
    return { userId, role, tenantId: getRequestTenantId(req) };
};

router.get('/tenant', async (req, res) => {
    const tenantId = getRequestTenantId(req);
    let tenant = await db('tenants').where({ id: tenantId }).first();
    if (!tenant) {
        const [created] = await db('tenants').insert({
            id: tenantId,
            name: tenantId,
            status: 'active',
            settings: JSON.stringify({}),
        }).returning('*');
        tenant = created;
    }
    res.json({ tenant });
});

router.get('/departments', async (req, res) => {
    const tenantId = getRequestTenantId(req);
    const rows = await db('departments').where({ tenant_id: tenantId }).orderBy('created_at', 'asc');
    res.json({ items: rows });
});

router.post('/departments', async (req, res) => {
    const principal = requireAdmin(req, res);
    if (!principal) return;
    const { name, parent_id } = req.body || {};
    if (!name) return res.status(400).json({ error: '部门名称必填。' });
    const [row] = await db('departments').insert({
        tenant_id: principal.tenantId,
        name,
        parent_id: parent_id || null,
        status: 'active',
    }).returning('*');
    res.status(201).json({ item: row });
});

router.get('/users', async (req, res) => {
    const principal = requireAdmin(req, res);
    if (!principal) return;
    const rows = await db('users')
        .leftJoin('departments', 'departments.id', 'users.department_id')
        .where('users.tenant_id', principal.tenantId)
        .select('users.id', 'users.username', 'users.display_name', 'users.fingerprint_id', 'users.role', 'users.status', 'users.department_id', 'users.created_at', 'users.last_login_at', 'users.failed_login_count', 'users.locked_until', 'users.password_changed_at', 'departments.name as department_name')
        .orderBy('users.created_at', 'desc');
    res.json({ items: rows });
});

router.post('/users/:userId/unlock', async (req, res) => {
    const principal = requireAdmin(req, res);
    if (!principal) return;
    const userId = Number(req.params.userId);
    const updated = await db('users').where({ id: userId, tenant_id: principal.tenantId }).update({
        failed_login_count: 0,
        locked_until: null,
        updated_at: db.fn.now(),
    });
    if (!updated) return res.status(404).json({ error: '用户不存在。' });
    res.json({ unlocked: true });
});

router.get('/roles', async (req, res) => {
    const principal = requireAdmin(req, res);
    if (!principal) return;
    res.json({ items: await listRolePermissions(principal.tenantId), permissions: listKnownPermissions() });
});

router.put('/roles/:role/permissions', async (req, res) => {
    const principal = requireAdmin(req, res);
    if (!principal) return;
    if (principal.role !== 'admin') return res.status(403).json({ error: '仅管理员可调整角色权限。' });
    const role = req.params.role;
    if (!Object.prototype.hasOwnProperty.call(ROLE_PERMISSIONS, role) || role === 'admin') {
        return res.status(400).json({ error: '该角色不支持动态调整。' });
    }
    const permissions = Array.isArray(req.body?.permissions) ? req.body.permissions : null;
    if (!permissions) return res.status(400).json({ error: 'permissions 必须是数组。' });
    const allowed = new Set(listKnownPermissions());
    const normalized = Array.from(new Set(permissions.filter((permission) => allowed.has(permission)))).sort();
    const existing = await db('role_permissions').where({ tenant_id: principal.tenantId, role }).first();
    if (existing) {
        await db('role_permissions').where({ id: existing.id }).update({
            permissions: JSON.stringify(normalized),
            updated_by: principal.userId,
            updated_at: db.fn.now(),
        });
    } else {
        await db('role_permissions').insert({
            tenant_id: principal.tenantId,
            role,
            permissions: JSON.stringify(normalized),
            updated_by: principal.userId,
        });
    }
    res.json({ item: { role, permissions: normalized, inherited: false } });
});

router.post('/users', async (req, res) => {
    const principal = requireAdmin(req, res);
    if (!principal) return;
    const { username, display_name, password, role, department_id } = req.body || {};
    if (!username || !password) return res.status(400).json({ error: '用户名和初始密码必填。' });
    const policy = validatePasswordPolicy(password);
    if (!policy.ok) return res.status(400).json({ error: `密码强度不足：${policy.errors.join('、')}。` });
    const exists = await db('users').where({ tenant_id: principal.tenantId, username }).first();
    if (exists) return res.status(409).json({ error: '用户名已存在。' });
    const [row] = await db('users').insert({
        fingerprint_id: `account:${principal.tenantId}:${username}`,
        tenant_id: principal.tenantId,
        username,
        display_name: display_name || username,
        password_hash: hashPassword(password),
        password_changed_at: db.fn.now(),
        role: role || 'reviewer',
        department_id: department_id || null,
        status: 'active',
    }).returning(['id', 'username', 'display_name', 'role', 'status', 'department_id', 'created_at']);
    res.status(201).json({ item: row });
});

router.patch('/users/:userId', async (req, res) => {
    const principal = requireAdmin(req, res);
    if (!principal) return;
    const userId = Number(req.params.userId);
    const { role, status, department_id, display_name } = req.body || {};
    const updates = {};
    if (role) updates.role = role;
    if (status) updates.status = status;
    if (display_name !== undefined) updates.display_name = display_name;
    if (department_id !== undefined) updates.department_id = department_id || null;
    if (!Object.keys(updates).length) return res.status(400).json({ error: '没有可更新字段。' });
    updates.updated_at = db.fn.now();
    const updated = await db('users').where({ id: userId, tenant_id: principal.tenantId }).update(updates);
    if (!updated) return res.status(404).json({ error: '用户不存在。' });
    res.json({ updated: true });
});

router.post('/users/:userId/reset-password', async (req, res) => {
    const principal = requireAdmin(req, res);
    if (!principal) return;
    const userId = Number(req.params.userId);
    const { password } = req.body || {};
    const policy = validatePasswordPolicy(password);
    if (!policy.ok) return res.status(400).json({ error: `密码强度不足：${policy.errors.join('、')}。` });
    const updated = await db('users').where({ id: userId, tenant_id: principal.tenantId }).update({
        password_hash: hashPassword(password),
        password_changed_at: db.fn.now(),
        failed_login_count: 0,
        locked_until: null,
        updated_at: db.fn.now(),
    });
    if (!updated) return res.status(404).json({ error: '用户不存在。' });
    res.json({ updated: true });
});

module.exports = router;
