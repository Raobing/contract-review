/**
 * @file routes/risks.js
 * @brief 合同风险整改闭环接口。
 */
const express = require('express');
const db = require('../database');
const { getRequestTenantId } = require('../services/tenantContext');
const { getRequestUserId } = require('../services/contractAnalysis/auth');

const router = express.Router();

const parseJsonSafe = (raw, fallback) => {
    if (raw == null) return fallback;
    if (typeof raw === 'object') return raw;
    try { return JSON.parse(raw); } catch { return fallback; }
};

const requirePrincipal = (req, res) => {
    const userId = getRequestUserId(req);
    if (!userId) {
        res.status(401).json({ error: 'User ID is required.' });
        return null;
    }
    return { userId, tenantId: getRequestTenantId(req), role: req.principal?.role || 'reviewer' };
};

router.post('/contracts/:contractId/sync-from-analysis', async (req, res) => {
    const principal = requirePrincipal(req, res);
    if (!principal) return;
    const contractId = Number(req.params.contractId);
    const contract = await db('contracts')
        .where({ id: contractId, tenant_id: principal.tenantId })
        .where((builder) => {
            builder.where({ user_id: principal.userId });
            if (['admin', 'legal_manager'].includes(principal.role)) builder.orWhereNotNull('id');
        })
        .first();
    if (!contract) return res.status(404).json({ error: '合同不存在或无权访问。' });

    const analysis = parseJsonSafe(contract.analysis_result || contract.analysis_partial_result, {});
    const disputePoints = Array.isArray(analysis.dispute_points) ? analysis.dispute_points : [];
    const hardViolations = Array.isArray(analysis.hard_violations) ? analysis.hard_violations : [];
    const rows = [
        ...disputePoints.map((item) => ({
            source_type: 'ai_review',
            severity: item.severity || '中',
            title: item.title || '未命名风险',
            description: item.dispute_rationale || item.plain_language || item.original_clause || '',
            suggestion: item.legal_reference || '',
        })),
        ...hardViolations.map((item) => ({
            source_type: 'rule_engine',
            severity: item.severity || '高',
            title: item.description || item.title || '硬性合规风险',
            description: item.detail || item.description || '',
            suggestion: item.suggestion || '',
        })),
    ];

    await db.transaction(async (trx) => {
        await trx('contract_risk_items').where({ tenant_id: principal.tenantId, contract_id: contractId, status: 'open' }).del();
        if (rows.length) {
            await trx('contract_risk_items').insert(rows.map((row) => ({
                tenant_id: principal.tenantId,
                contract_id: contractId,
                ...row,
                status: 'open',
                owner_user_id: principal.userId,
            })));
        }
        await trx('contracts').where({ id: contractId, tenant_id: principal.tenantId }).update({
            risk_status: rows.length ? 'open' : 'cleared',
            updated_at: trx.fn.now(),
        });
    });
    res.json({ synced: rows.length });
});

router.get('/contracts/:contractId', async (req, res) => {
    const principal = requirePrincipal(req, res);
    if (!principal) return;
    const rows = await db('contract_risk_items')
        .where({ tenant_id: principal.tenantId, contract_id: Number(req.params.contractId) })
        .orderBy('created_at', 'desc');
    res.json({ items: rows });
});

router.patch('/:riskId', async (req, res) => {
    const principal = requirePrincipal(req, res);
    if (!principal) return;
    const riskId = Number(req.params.riskId);
    const { status, comment } = req.body || {};
    if (!['open', 'accepted', 'ignored', 'resolved'].includes(status)) {
        return res.status(400).json({ error: '风险状态不合法。' });
    }
    const risk = await db('contract_risk_items').where({ id: riskId, tenant_id: principal.tenantId }).first();
    if (!risk) return res.status(404).json({ error: '风险项不存在。' });
    if (risk.owner_user_id && Number(risk.owner_user_id) !== Number(principal.userId) && !['admin', 'legal_manager'].includes(principal.role)) {
        return res.status(403).json({ error: '无权处理该风险项。' });
    }
    await db('contract_risk_items').where({ id: riskId }).update({
        status,
        description: comment ? `${risk.description || ''}\n\n处理备注：${comment}` : risk.description,
        resolved_by: ['resolved', 'ignored', 'accepted'].includes(status) ? principal.userId : null,
        resolved_at: ['resolved', 'ignored', 'accepted'].includes(status) ? db.fn.now() : null,
        updated_at: db.fn.now(),
    });
    const remaining = await db('contract_risk_items')
        .where({ tenant_id: principal.tenantId, contract_id: risk.contract_id, status: 'open' })
        .count({ count: '*' })
        .first();
    await db('contracts').where({ id: risk.contract_id, tenant_id: principal.tenantId }).update({
        risk_status: Number(remaining?.count || 0) > 0 ? 'open' : 'cleared',
        updated_at: db.fn.now(),
    });
    res.json({ updated: true });
});

module.exports = router;
