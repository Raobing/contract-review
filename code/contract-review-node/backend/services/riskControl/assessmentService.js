const db = require('../../database');

const parseJsonSafe = (raw, fallback = {}) => {
    if (raw == null) return fallback;
    if (typeof raw === 'object') return raw;
    try { return JSON.parse(raw); } catch { return fallback; }
};

const levelFromScore = (score) => {
    if (score >= 85) return 'critical';
    if (score >= 60) return 'high';
    if (score >= 30) return 'medium';
    return 'low';
};

const conclusionFromHits = (score, hits) => {
    if (hits.some((hit) => hit.action === 'block') || score >= 85) return 'block';
    if (hits.some((hit) => hit.action === 'require_exception')) return 'exception_required';
    if (hits.some((hit) => hit.action === 'require_approval') || score >= 60) return 'approve';
    if (hits.length || score >= 30) return 'rectify';
    return 'pass';
};

const severityWeight = (severity) => ({
    critical: 40,
    high: 30,
    medium: 15,
    low: 5,
    '高': 30,
    '中': 15,
    '低': 5,
}[severity] || 10);

async function seedDefaultRules(tenantId, userId) {
    const existing = await db('risk_rules').where({ tenant_id: tenantId }).count({ count: '*' }).first();
    if (Number(existing?.count || 0) > 0) return;
    const defaults = [
        {
            name: '黑名单相对方阻断',
            category: 'counterparty',
            target_type: 'counterparty',
            condition_json: { field: 'counterparty.blacklisted', operator: 'eq', value: true },
            severity: 'critical',
            score: 60,
            action: 'block',
        },
        {
            name: '高风险相对方升级审批',
            category: 'counterparty',
            target_type: 'counterparty',
            condition_json: { field: 'counterparty.risk_level', operator: 'in', value: ['high'] },
            severity: 'high',
            score: 35,
            action: 'require_approval',
        },
        {
            name: '大额合同风控复核',
            category: 'contract',
            target_type: 'contract',
            condition_json: { field: 'application.amount', operator: 'gte', value: 1000000 },
            severity: 'high',
            score: 30,
            action: 'require_approval',
        },
        {
            name: 'AI 高风险条款要求整改',
            category: 'ai_review',
            target_type: 'contract',
            condition_json: { field: 'ai.high_risk_count', operator: 'gte', value: 1 },
            severity: 'high',
            score: 25,
            action: 'require_approval',
        },
        {
            name: '履约节点逾期预警',
            category: 'performance',
            target_type: 'obligation',
            condition_json: { field: 'obligation.overdue_count', operator: 'gte', value: 1 },
            severity: 'medium',
            score: 20,
            action: 'warn',
        },
    ];
    await db('risk_rules').insert(defaults.map((rule) => ({
        tenant_id: tenantId,
        created_by: userId || null,
        ...rule,
        condition_json: JSON.stringify(rule.condition_json),
    })));
}

function getFieldValue(context, path) {
    return path.split('.').reduce((value, key) => (value == null ? undefined : value[key]), context);
}

function conditionMatches(condition, context) {
    const value = getFieldValue(context, condition.field);
    const expected = condition.value;
    switch (condition.operator) {
        case 'eq': return value === expected;
        case 'neq': return value !== expected;
        case 'gte': return Number(value || 0) >= Number(expected || 0);
        case 'lte': return Number(value || 0) <= Number(expected || 0);
        case 'gt': return Number(value || 0) > Number(expected || 0);
        case 'lt': return Number(value || 0) < Number(expected || 0);
        case 'in': return Array.isArray(expected) && expected.includes(value);
        case 'contains': return String(value || '').includes(String(expected || ''));
        default: return false;
    }
}

async function buildAssessmentContext(tenantId, contractId) {
    const contract = await db('contracts').where({ tenant_id: tenantId, id: contractId }).first();
    if (!contract) return null;
    const application = await db('contract_applications')
        .where({ tenant_id: tenantId, contract_id: contractId })
        .orderBy('created_at', 'desc')
        .first();
    const counterparty = application?.counterparty_id
        ? await db('counterparties').where({ tenant_id: tenantId, id: application.counterparty_id }).first()
        : null;
    const riskItems = await db('contract_risk_items').where({ tenant_id: tenantId, contract_id: contractId });
    const obligations = await db('contract_obligations').where({ tenant_id: tenantId, contract_id: contractId });
    const today = new Date().toISOString().slice(0, 10);
    const highRiskCount = riskItems.filter((item) => ['高', 'high', 'critical'].includes(item.severity) && item.status === 'open').length;
    const overdueCount = obligations.filter((item) => item.status === 'overdue' || (item.status === 'pending' && item.due_date && String(item.due_date).slice(0, 10) < today)).length;
    return {
        contract,
        application: application || {},
        counterparty: counterparty || {},
        ai: {
            open_risk_count: riskItems.filter((item) => item.status === 'open').length,
            high_risk_count: highRiskCount,
        },
        obligation: {
            total_count: obligations.length,
            overdue_count: overdueCount,
        },
    };
}

async function assessContract({ tenantId, userId, contractId }) {
    const context = await buildAssessmentContext(tenantId, contractId);
    if (!context) {
        const error = new Error('合同不存在。');
        error.status = 404;
        throw error;
    }
    await seedDefaultRules(tenantId, userId);
    const rules = await db('risk_rules').where({ tenant_id: tenantId, is_active: true }).orderBy('id', 'asc');
    const hits = [];
    for (const rule of rules) {
        const condition = parseJsonSafe(rule.condition_json, {});
        if (!condition.field || !conditionMatches(condition, context)) continue;
        hits.push({
            rule_id: rule.id,
            source_type: 'rule',
            title: rule.name,
            description: `命中规则：${rule.name}`,
            severity: rule.severity,
            score: Number(rule.score || 0),
            action: rule.action,
            evidence: {
                condition,
                value: getFieldValue(context, condition.field),
            },
        });
    }
    for (const risk of await db('contract_risk_items').where({ tenant_id: tenantId, contract_id: contractId, status: 'open' })) {
        hits.push({
            rule_id: null,
            source_type: risk.source_type || 'ai_review',
            title: risk.title,
            description: risk.description || '',
            severity: risk.severity,
            score: severityWeight(risk.severity),
            action: ['高', 'high', 'critical'].includes(risk.severity) ? 'require_approval' : 'warn',
            evidence: { risk_item_id: risk.id },
        });
    }
    const score = Math.min(100, hits.reduce((sum, hit) => sum + Number(hit.score || 0), 0));
    const level = levelFromScore(score);
    const conclusion = conclusionFromHits(score, hits);
    const summary = hits.length
        ? `综合评分 ${score}，命中 ${hits.length} 项风控因素，结论：${conclusion}。`
        : '未命中明显风控因素，准入通过。';
    let assessment;
    await db.transaction(async (trx) => {
        await trx('risk_assessments').where({ tenant_id: tenantId, contract_id: contractId, status: 'active' }).update({ status: 'superseded', updated_at: trx.fn.now() });
        [assessment] = await trx('risk_assessments').insert({
            tenant_id: tenantId,
            contract_id: contractId,
            counterparty_id: context.application.counterparty_id || null,
            score,
            level,
            conclusion,
            summary,
            status: 'active',
            assessed_by: userId,
            assessed_at: trx.fn.now(),
        }).returning('*');
        if (hits.length) {
            await trx('risk_assessment_items').insert(hits.map((hit) => ({
                tenant_id: tenantId,
                assessment_id: assessment.id,
                rule_id: hit.rule_id,
                source_type: hit.source_type,
                title: hit.title,
                description: hit.description,
                severity: hit.severity,
                score: hit.score,
                action: hit.action,
                evidence: JSON.stringify(hit.evidence || {}),
            })));
        }
        await trx('contracts').where({ tenant_id: tenantId, id: contractId }).update({
            risk_status: conclusion === 'pass' ? 'cleared' : 'open',
            updated_at: trx.fn.now(),
        });
    });
    return getAssessment(tenantId, assessment.id);
}

async function getAssessment(tenantId, assessmentId) {
    const assessment = await db('risk_assessments as a')
        .leftJoin('contracts as c', 'c.id', 'a.contract_id')
        .leftJoin('counterparties as cp', 'cp.id', 'a.counterparty_id')
        .where('a.tenant_id', tenantId)
        .where('a.id', assessmentId)
        .select('a.*', 'c.original_filename', 'cp.name as counterparty_name')
        .first();
    if (!assessment) return null;
    const items = await db('risk_assessment_items').where({ tenant_id: tenantId, assessment_id: assessment.id }).orderBy('score', 'desc');
    return { ...assessment, items };
}

module.exports = {
    assessContract,
    getAssessment,
    seedDefaultRules,
    levelFromScore,
    conclusionFromHits,
    severityWeight,
};
