/**
 * @file routes/audit.js
 * @brief 审计日志查询接口。
 */
const express = require('express');
const db = require('../database');
const { getRequestTenantId } = require('../services/tenantContext');
const { getRequestUserId } = require('../services/contractAnalysis/auth');

const router = express.Router();

const escapeCsv = (value) => {
    if (value == null) return '';
    const text = typeof value === 'string' ? value : JSON.stringify(value);
    return `"${text.replace(/"/g, '""')}"`;
};

router.get('/logs', async (req, res) => {
    const userId = getRequestUserId(req);
    if (!userId) return res.status(401).json({ error: 'User ID is required.' });
    const role = req.principal?.role || 'reviewer';
    if (!['admin', 'auditor', 'legal_manager'].includes(role)) {
        return res.status(403).json({ error: '无权查看审计日志。' });
    }
    const tenantId = getRequestTenantId(req);
    const page = Math.max(1, Number(req.query.page || 1));
    const pageSize = Math.min(100, Math.max(1, Number(req.query.page_size || 20)));
    const query = db('audit_logs').where({ tenant_id: tenantId });
    if (req.query.action) query.andWhere('action', 'like', `%${req.query.action}%`);
    if (req.query.resource_type) query.andWhere('resource_type', req.query.resource_type);
    if (req.query.user_id) query.andWhere('user_id', Number(req.query.user_id));
    if (req.query.ip_address) query.andWhere('ip_address', 'like', `%${req.query.ip_address}%`);
    if (req.query.start_date) query.andWhere('created_at', '>=', new Date(req.query.start_date));
    if (req.query.end_date) query.andWhere('created_at', '<=', new Date(req.query.end_date));
    if (req.query.format === 'csv') {
        const rows = await query.clone().orderBy('created_at', 'desc').limit(5000);
        const header = ['id', 'created_at', 'user_id', 'actor_role', 'action', 'resource_type', 'resource_id', 'ip_address', 'request_id', 'metadata'];
        const lines = [
            header.join(','),
            ...rows.map((row) => header.map((key) => escapeCsv(row[key])).join(',')),
        ];
        res.setHeader('Content-Type', 'text/csv; charset=utf-8');
        res.setHeader('Content-Disposition', 'attachment; filename="audit-logs.csv"');
        return res.send(`\uFEFF${lines.join('\n')}`);
    }
    const [{ count }] = await query.clone().count({ count: '*' });
    const rows = await query.clone()
        .orderBy('created_at', 'desc')
        .limit(pageSize)
        .offset((page - 1) * pageSize);
    res.json({ items: rows, total: Number(count || 0), page, page_size: pageSize });
});

module.exports = router;
