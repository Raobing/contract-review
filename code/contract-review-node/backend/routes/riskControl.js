/**
 * @file routes/riskControl.js
 * @brief 企业合同风控中心接口：规则、评估、豁免、看板。
 */
const express = require('express');
const db = require('../database');
const { getRequestTenantId } = require('../services/tenantContext');
const { getRequestUserId } = require('../services/contractAnalysis/auth');
const { assessContract, getAssessment, seedDefaultRules } = require('../services/riskControl/assessmentService');
const { requirePermission } = require('../services/permissions');

const router = express.Router();

const parseJsonSafe = (raw, fallback = {}) => {
    if (raw == null) return fallback;
    if (typeof raw === 'object') return raw;
    try { return JSON.parse(raw); } catch { return fallback; }
};

const principal = (req, res) => {
    const userId = getRequestUserId(req);
    if (!userId) {
        res.status(401).json({ error: 'User ID is required.' });
        return null;
    }
    return { userId, tenantId: getRequestTenantId(req), role: req.principal?.role || 'reviewer' };
};

router.get('/rules', requirePermission('risk:read'), async (req, res) => {
    const p = principal(req, res); if (!p) return;
    await seedDefaultRules(p.tenantId, p.userId);
    const rows = await db('risk_rules')
        .where({ tenant_id: p.tenantId })
        .orderBy('created_at', 'desc')
        .limit(200);
    res.json({ items: rows.map((row) => ({ ...row, condition_json: parseJsonSafe(row.condition_json, {}) })) });
});

router.post('/rules', requirePermission('risk:rule:write'), async (req, res) => {
    const p = principal(req, res); if (!p) return;
    const { name, category, target_type, condition_json, severity, score, action } = req.body || {};
    if (!name || !condition_json?.field || !condition_json?.operator) {
        return res.status(400).json({ error: '规则名称和条件必填。' });
    }
    const [row] = await db('risk_rules').insert({
        tenant_id: p.tenantId,
        name,
        category: category || 'contract',
        target_type: target_type || 'contract',
        condition_json: JSON.stringify(condition_json),
        severity: severity || 'medium',
        score: Number(score || 10),
        action: action || 'warn',
        is_active: true,
        created_by: p.userId,
    }).returning('*');
    res.status(201).json({ item: { ...row, condition_json: parseJsonSafe(row.condition_json, {}) } });
});

router.patch('/rules/:id', requirePermission('risk:rule:write'), async (req, res) => {
    const p = principal(req, res); if (!p) return;
    const updates = {};
    ['name', 'category', 'target_type', 'severity', 'action'].forEach((key) => {
        if (req.body[key] !== undefined) updates[key] = req.body[key];
    });
    if (req.body.score !== undefined) updates.score = Number(req.body.score || 0);
    if (req.body.is_active !== undefined) updates.is_active = !!req.body.is_active;
    if (req.body.condition_json !== undefined) updates.condition_json = JSON.stringify(req.body.condition_json || {});
    updates.updated_at = db.fn.now();
    const count = await db('risk_rules').where({ tenant_id: p.tenantId, id: req.params.id }).update(updates);
    if (!count) return res.status(404).json({ error: '风控规则不存在。' });
    res.json({ updated: true });
});

router.post('/contracts/:contractId/assess', requirePermission('risk:assess'), async (req, res, next) => {
    const p = principal(req, res); if (!p) return;
    try {
        const result = await assessContract({ tenantId: p.tenantId, userId: p.userId, contractId: Number(req.params.contractId) });
        res.json({ item: result });
    } catch (error) {
        if (error.status) return res.status(error.status).json({ error: error.message });
        next(error);
    }
});

router.get('/contracts/:contractId/assessment', requirePermission('risk:read'), async (req, res) => {
    const p = principal(req, res); if (!p) return;
    const row = await db('risk_assessments')
        .where({ tenant_id: p.tenantId, contract_id: Number(req.params.contractId), status: 'active' })
        .orderBy('assessed_at', 'desc')
        .first();
    if (!row) return res.json({ item: null });
    res.json({ item: await getAssessment(p.tenantId, row.id) });
});

router.get('/assessments', requirePermission('risk:read'), async (req, res) => {
    const p = principal(req, res); if (!p) return;
    const query = db('risk_assessments as a')
        .leftJoin('contracts as c', 'c.id', 'a.contract_id')
        .leftJoin('counterparties as cp', 'cp.id', 'a.counterparty_id')
        .where('a.tenant_id', p.tenantId)
        .where('a.status', req.query.status || 'active')
        .select('a.*', 'c.original_filename', 'cp.name as counterparty_name');
    if (req.query.level) query.andWhere('a.level', req.query.level);
    const rows = await query.orderBy('a.assessed_at', 'desc').limit(100);
    res.json({ items: rows });
});

router.post('/exceptions', requirePermission('risk:exception:apply'), async (req, res) => {
    const p = principal(req, res); if (!p) return;
    const { contract_id, risk_item_id, assessment_item_id, reason, commitment, effective_until } = req.body || {};
    if (!contract_id || !reason) return res.status(400).json({ error: '合同和豁免理由必填。' });
    const [row] = await db('risk_exceptions').insert({
        tenant_id: p.tenantId,
        contract_id,
        risk_item_id: risk_item_id || null,
        assessment_item_id: assessment_item_id || null,
        applicant_user_id: p.userId,
        reason,
        commitment: commitment || '',
        status: 'pending',
        effective_until: effective_until || null,
    }).returning('*');
    res.status(201).json({ item: row });
});

router.get('/exceptions', requirePermission('risk:read'), async (req, res) => {
    const p = principal(req, res); if (!p) return;
    const query = db('risk_exceptions as e')
        .leftJoin('contracts as c', 'c.id', 'e.contract_id')
        .where('e.tenant_id', p.tenantId)
        .select('e.*', 'c.original_filename');
    if (req.query.status) query.andWhere('e.status', req.query.status);
    const rows = await query.orderBy('e.created_at', 'desc').limit(100);
    res.json({ items: rows });
});

router.post('/exceptions/:id/decision', requirePermission('risk:exception:approve'), async (req, res) => {
    const p = principal(req, res); if (!p) return;
    const { decision, comment } = req.body || {};
    if (!['approved', 'rejected'].includes(decision)) return res.status(400).json({ error: '审批结论不合法。' });
    const count = await db('risk_exceptions').where({ tenant_id: p.tenantId, id: req.params.id, status: 'pending' }).update({
        status: decision,
        approver_user_id: p.userId,
        decision_comment: comment || '',
        updated_at: db.fn.now(),
    });
    if (!count) return res.status(404).json({ error: '待审批豁免不存在。' });
    res.json({ updated: true });
});

router.get('/dashboard', requirePermission('risk:read'), async (req, res) => {
    const p = principal(req, res); if (!p) return;
    await seedDefaultRules(p.tenantId, p.userId);
    const [assessmentRows, openRisks, overdueObligations, exceptions, blacklisted, rules] = await Promise.all([
        db('risk_assessments').where({ tenant_id: p.tenantId, status: 'active' }).select('level', 'conclusion', 'score'),
        db('contract_risk_items').where({ tenant_id: p.tenantId, status: 'open' }).count({ count: '*' }).first(),
        db('contract_obligations').where({ tenant_id: p.tenantId, status: 'overdue' }).count({ count: '*' }).first(),
        db('risk_exceptions').where({ tenant_id: p.tenantId, status: 'pending' }).count({ count: '*' }).first(),
        db('counterparties').where({ tenant_id: p.tenantId, blacklisted: true }).count({ count: '*' }).first(),
        db('risk_rules').where({ tenant_id: p.tenantId, is_active: true }).count({ count: '*' }).first(),
    ]);
    const byLevel = assessmentRows.reduce((acc, item) => {
        acc[item.level] = (acc[item.level] || 0) + 1;
        return acc;
    }, {});
    const byConclusion = assessmentRows.reduce((acc, item) => {
        acc[item.conclusion] = (acc[item.conclusion] || 0) + 1;
        return acc;
    }, {});
    const avgScore = assessmentRows.length
        ? Math.round(assessmentRows.reduce((sum, item) => sum + Number(item.score || 0), 0) / assessmentRows.length)
        : 0;
    res.json({
        metrics: {
            assessment_count: assessmentRows.length,
            avg_score: avgScore,
            open_risk_count: Number(openRisks?.count || 0),
            overdue_obligation_count: Number(overdueObligations?.count || 0),
            pending_exception_count: Number(exceptions?.count || 0),
            blacklisted_counterparty_count: Number(blacklisted?.count || 0),
            active_rule_count: Number(rules?.count || 0),
        },
        byLevel,
        byConclusion,
    });
});

module.exports = router;
