/**
 * @file routes/contracts/ledgerRoutes.js
 * @brief 合同台账查询与导出。
 */
const db = require('../../database');
const { requireRequestUserId, getRequestTenantId } = require('../../services/contractAnalysis/auth');

const escapeCsv = (value) => {
    const text = String(value ?? '');
    if (/[",\n]/.test(text)) return `"${text.replace(/"/g, '""')}"`;
    return text;
};

module.exports = function (router) {
    router.get('/ledger', async (req, res) => {
        const userId = requireRequestUserId(req, res);
        if (!userId) return;
        const tenantId = getRequestTenantId(req);
        const role = req.principal?.role || 'reviewer';
        const query = db('contracts as c')
            .leftJoin('contract_applications as a', 'a.contract_id', 'c.id')
            .leftJoin('counterparties as cp', 'cp.id', 'a.counterparty_id')
            .leftJoin('departments as d', 'd.id', 'c.owner_department_id')
            .where('c.tenant_id', tenantId)
            .select(
                'c.id',
                'c.original_filename',
                'c.status',
                'c.lifecycle_status',
                'c.approval_status',
                'c.risk_status',
                'c.sensitivity_level',
                'c.created_at',
                'c.updated_at',
                'a.title as application_title',
                'a.contract_type',
                'a.amount',
                'a.currency',
                'a.expected_sign_date',
                'cp.name as counterparty_name',
                'cp.risk_level as counterparty_risk_level',
                'd.name as department_name',
            );
        if (!['admin', 'legal_manager', 'risk_manager'].includes(role)) query.andWhere('c.user_id', userId);
        if (req.query.q) {
            const q = `%${req.query.q}%`;
            query.andWhere((builder) => builder.where('c.original_filename', 'like', q).orWhere('a.title', 'like', q).orWhere('cp.name', 'like', q));
        }
        if (req.query.lifecycle_status) query.andWhere('c.lifecycle_status', req.query.lifecycle_status);
        if (req.query.approval_status) query.andWhere('c.approval_status', req.query.approval_status);
        if (req.query.risk_status) query.andWhere('c.risk_status', req.query.risk_status);
        if (req.query.contract_type) query.andWhere('a.contract_type', req.query.contract_type);
        const rows = await query.orderBy('c.created_at', 'desc').limit(Math.min(Number(req.query.page_size || 100), 500));
        if (req.query.format === 'csv') {
            const header = ['ID', '合同名称', '立项标题', '合同类型', '相对方', '金额', '币种', '生命周期', '审批状态', '风险状态', '部门', '创建时间'];
            const lines = rows.map((row) => [
                row.id,
                row.original_filename,
                row.application_title,
                row.contract_type,
                row.counterparty_name,
                row.amount,
                row.currency,
                row.lifecycle_status,
                row.approval_status,
                row.risk_status,
                row.department_name,
                row.created_at,
            ].map(escapeCsv).join(','));
            res.setHeader('Content-Type', 'text/csv; charset=utf-8');
            res.setHeader('Content-Disposition', 'attachment; filename="contract-ledger.csv"');
            return res.send(`\uFEFF${header.map(escapeCsv).join(',')}\n${lines.join('\n')}`);
        }
        res.json({ items: rows, total: rows.length });
    });
};
