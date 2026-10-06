/**
 * @file routes/business.js
 * @brief 合同立项、相对方档案、履约节点和通知待办接口。
 */
const express = require('express');
const db = require('../database');
const { getRequestTenantId } = require('../services/tenantContext');
const { getRequestUserId } = require('../services/contractAnalysis/auth');

const router = express.Router();

const principal = (req, res) => {
    const userId = getRequestUserId(req);
    if (!userId) {
        res.status(401).json({ error: 'User ID is required.' });
        return null;
    }
    return { userId, tenantId: getRequestTenantId(req), role: req.principal?.role || 'reviewer' };
};

const canManage = (role) => ['admin', 'legal_manager'].includes(role);

const createNotification = async ({ tenantId, userId, type, title, content, resourceType, resourceId }) => {
    if (!userId) return;
    const existing = await db('notification_tasks')
        .where({
            tenant_id: tenantId,
            user_id: userId,
            type,
            resource_type: resourceType || null,
            resource_id: resourceId || null,
            status: 'unread',
        })
        .first();
    if (existing) return existing;
    await db('notification_tasks').insert({
        tenant_id: tenantId,
        user_id: userId,
        type,
        title,
        content: content || '',
        resource_type: resourceType || null,
        resource_id: resourceId || null,
        status: 'unread',
    });
};

const todayIso = () => new Date().toISOString().slice(0, 10);
const addDaysIso = (days) => {
    const date = new Date();
    date.setDate(date.getDate() + days);
    return date.toISOString().slice(0, 10);
};

const scanBusinessReminders = async ({ tenantId, userId, role }) => {
    const today = todayIso();
    const signWindow = addDaysIso(Number(process.env.SIGN_REMIND_DAYS || 7));
    const renewalWindow = addDaysIso(Number(process.env.RENEWAL_REMIND_DAYS || 30));
    const approvalHours = Number(process.env.APPROVAL_SLA_HOURS || 48);
    const approvalDeadline = new Date(Date.now() - approvalHours * 60 * 60 * 1000);
    const stats = { approval_overdue: 0, sign_due: 0, obligation_overdue: 0, renewal_due: 0 };

    const overdueApprovals = await db('approval_tasks as t')
        .leftJoin('contracts as c', 'c.id', 't.contract_id')
        .where('t.tenant_id', tenantId)
        .where('t.status', 'pending')
        .where('t.created_at', '<=', approvalDeadline)
        .modify((query) => {
            if (!canManage(role)) query.andWhere('t.assignee_user_id', userId);
        })
        .select('t.id', 't.assignee_user_id', 't.assignee_value', 'c.original_filename');
    for (const task of overdueApprovals) {
        const targetUserId = task.assignee_user_id || userId;
        await createNotification({
            tenantId,
            userId: targetUserId,
            type: 'approval_sla',
            title: '审批任务已超过 SLA',
            content: `审批任务「${task.original_filename || `#${task.id}`}」已超过 ${approvalHours} 小时未处理。`,
            resourceType: 'approval_task',
            resourceId: task.id,
        });
    }
    stats.approval_overdue = overdueApprovals.length;

    const signDue = await db('contract_applications')
        .where({ tenant_id: tenantId })
        .whereIn('status', ['submitted', 'approved', 'in_progress'])
        .whereNotNull('expected_sign_date')
        .where('expected_sign_date', '<=', signWindow)
        .modify((query) => {
            if (!canManage(role)) query.andWhere('applicant_user_id', userId);
        })
        .select('id', 'title', 'applicant_user_id', 'expected_sign_date');
    for (const item of signDue) {
        await createNotification({
            tenantId,
            userId: item.applicant_user_id || userId,
            type: 'sign_due',
            title: '合同预计签署日期临近',
            content: `立项「${item.title}」预计签署日为 ${String(item.expected_sign_date).slice(0, 10)}。`,
            resourceType: 'contract_application',
            resourceId: item.id,
        });
    }
    stats.sign_due = signDue.length;

    const overdueObligations = await db('contract_obligations')
        .where({ tenant_id: tenantId, status: 'pending' })
        .whereNotNull('due_date')
        .where('due_date', '<', today)
        .modify((query) => {
            if (!canManage(role)) query.andWhere('owner_user_id', userId);
        })
        .select('id', 'title', 'owner_user_id', 'due_date');
    for (const item of overdueObligations) {
        await db('contract_obligations').where({ id: item.id }).update({ status: 'overdue', updated_at: db.fn.now() });
        await createNotification({
            tenantId,
            userId: item.owner_user_id || userId,
            type: 'obligation_overdue',
            title: '合同履约节点已逾期',
            content: `履约节点「${item.title}」已于 ${String(item.due_date).slice(0, 10)} 到期。`,
            resourceType: 'contract_obligation',
            resourceId: item.id,
        });
    }
    stats.obligation_overdue = overdueObligations.length;

    const renewalDue = await db('contract_obligations')
        .where({ tenant_id: tenantId })
        .whereIn('status', ['pending', 'overdue'])
        .where({ type: 'renewal' })
        .whereNotNull('due_date')
        .where('due_date', '<=', renewalWindow)
        .modify((query) => {
            if (!canManage(role)) query.andWhere('owner_user_id', userId);
        })
        .select('id', 'title', 'owner_user_id', 'due_date');
    for (const item of renewalDue) {
        await createNotification({
            tenantId,
            userId: item.owner_user_id || userId,
            type: 'renewal_due',
            title: '合同续约节点临近',
            content: `续约节点「${item.title}」计划日期为 ${String(item.due_date).slice(0, 10)}。`,
            resourceType: 'contract_obligation',
            resourceId: item.id,
        });
    }
    stats.renewal_due = renewalDue.length;
    return stats;
};

router.get('/workbench', async (req, res) => {
    const p = principal(req, res); if (!p) return;
    const [notifications, approvals, applications, obligations, renewals] = await Promise.all([
        db('notification_tasks').where({ tenant_id: p.tenantId, user_id: p.userId, status: 'unread' }).count({ count: '*' }).first(),
        db('approval_tasks').where({ tenant_id: p.tenantId, status: 'pending' }).modify((query) => {
            if (!canManage(p.role)) query.andWhere('assignee_user_id', p.userId);
        }).count({ count: '*' }).first(),
        db('contract_applications').where({ tenant_id: p.tenantId }).modify((query) => {
            if (!canManage(p.role)) query.andWhere('applicant_user_id', p.userId);
        }).whereIn('status', ['submitted', 'approved', 'in_progress']).count({ count: '*' }).first(),
        db('contract_obligations').where({ tenant_id: p.tenantId }).modify((query) => {
            if (!canManage(p.role)) query.andWhere('owner_user_id', p.userId);
        }).whereIn('status', ['pending', 'overdue']).count({ count: '*' }).first(),
        db('contract_obligations').where({ tenant_id: p.tenantId, type: 'renewal' }).modify((query) => {
            if (!canManage(p.role)) query.andWhere('owner_user_id', p.userId);
        }).whereIn('status', ['pending', 'overdue']).count({ count: '*' }).first(),
    ]);
    res.json({
        summary: {
            unread_notifications: Number(notifications?.count || 0),
            pending_approvals: Number(approvals?.count || 0),
            active_applications: Number(applications?.count || 0),
            open_obligations: Number(obligations?.count || 0),
            renewal_tasks: Number(renewals?.count || 0),
        },
    });
});

router.post('/reminders/scan', async (req, res) => {
    const p = principal(req, res); if (!p) return;
    const stats = await scanBusinessReminders(p);
    res.json({ scanned: true, stats });
});

router.scanBusinessReminders = scanBusinessReminders;

router.get('/counterparties', async (req, res) => {
    const p = principal(req, res); if (!p) return;
    const query = db('counterparties').where({ tenant_id: p.tenantId });
    if (req.query.q) query.andWhere('name', 'like', `%${req.query.q}%`);
    const rows = await query.orderBy('updated_at', 'desc').limit(100);
    res.json({ items: rows });
});

router.post('/counterparties', async (req, res) => {
    const p = principal(req, res); if (!p) return;
    const { name, unified_code, legal_representative, company_status, risk_level, blacklisted } = req.body || {};
    if (!name) return res.status(400).json({ error: '相对方名称必填。' });
    const [row] = await db('counterparties').insert({
        tenant_id: p.tenantId,
        name,
        unified_code: unified_code || null,
        legal_representative: legal_representative || null,
        company_status: company_status || null,
        risk_level: risk_level || 'unknown',
        blacklisted: !!blacklisted,
        risk_profile: JSON.stringify(req.body.risk_profile || {}),
    }).returning('*');
    res.status(201).json({ item: row });
});

router.patch('/counterparties/:id', async (req, res) => {
    const p = principal(req, res); if (!p) return;
    if (!canManage(p.role)) return res.status(403).json({ error: '无权维护相对方档案。' });
    const updates = {};
    ['name', 'unified_code', 'legal_representative', 'company_status', 'risk_level'].forEach((key) => {
        if (req.body[key] !== undefined) updates[key] = req.body[key];
    });
    if (req.body.blacklisted !== undefined) updates.blacklisted = !!req.body.blacklisted;
    updates.updated_at = db.fn.now();
    const count = await db('counterparties').where({ id: req.params.id, tenant_id: p.tenantId }).update(updates);
    if (!count) return res.status(404).json({ error: '相对方不存在。' });
    res.json({ updated: true });
});

router.get('/applications', async (req, res) => {
    const p = principal(req, res); if (!p) return;
    const query = db('contract_applications as a')
        .leftJoin('counterparties as c', 'c.id', 'a.counterparty_id')
        .where('a.tenant_id', p.tenantId)
        .select('a.*', 'c.name as counterparty_name');
    if (!canManage(p.role)) query.andWhere('a.applicant_user_id', p.userId);
    const rows = await query.orderBy('a.created_at', 'desc').limit(100);
    res.json({ items: rows });
});

router.post('/applications', async (req, res) => {
    const p = principal(req, res); if (!p) return;
    const { title, contract_type, amount, currency, budget_source, expected_sign_date, purpose, counterparty_id } = req.body || {};
    if (!title) return res.status(400).json({ error: '立项标题必填。' });
    const [row] = await db('contract_applications').insert({
        tenant_id: p.tenantId,
        applicant_user_id: p.userId,
        department_id: req.principal?.departmentId || null,
        counterparty_id: counterparty_id || null,
        title,
        contract_type: contract_type || null,
        amount: amount || null,
        currency: currency || 'CNY',
        budget_source: budget_source || null,
        expected_sign_date: expected_sign_date || null,
        purpose: purpose || '',
        status: 'submitted',
        metadata: JSON.stringify({}),
    }).returning('*');
    await createNotification({
        tenantId: p.tenantId,
        userId: p.userId,
        type: 'contract_application',
        title: '合同立项已提交',
        content: `立项「${title}」已进入合同业务流程。`,
        resourceType: 'contract_application',
        resourceId: row.id,
    });
    res.status(201).json({ item: row });
});

router.patch('/applications/:id', async (req, res) => {
    const p = principal(req, res); if (!p) return;
    const app = await db('contract_applications').where({ id: req.params.id, tenant_id: p.tenantId }).first();
    if (!app) return res.status(404).json({ error: '立项不存在。' });
    if (app.applicant_user_id !== p.userId && !canManage(p.role)) return res.status(403).json({ error: '无权处理该立项。' });
    const updates = {};
    ['status', 'contract_id', 'counterparty_id', 'title', 'contract_type', 'amount', 'budget_source', 'expected_sign_date', 'purpose'].forEach((key) => {
        if (req.body[key] !== undefined) updates[key] = req.body[key];
    });
    updates.updated_at = db.fn.now();
    await db('contract_applications').where({ id: app.id }).update(updates);
    res.json({ updated: true });
});

router.get('/contracts/:contractId/obligations', async (req, res) => {
    const p = principal(req, res); if (!p) return;
    const rows = await db('contract_obligations')
        .where({ tenant_id: p.tenantId, contract_id: req.params.contractId })
        .orderBy('due_date', 'asc');
    res.json({ items: rows });
});

router.post('/contracts/:contractId/obligations', async (req, res) => {
    const p = principal(req, res); if (!p) return;
    const contract = await db('contracts').where({ id: req.params.contractId, tenant_id: p.tenantId }).first();
    if (!contract) return res.status(404).json({ error: '合同不存在。' });
    const { title, type, description, amount, due_date, owner_user_id } = req.body || {};
    if (!title) return res.status(400).json({ error: '履约节点标题必填。' });
    const [row] = await db('contract_obligations').insert({
        tenant_id: p.tenantId,
        contract_id: contract.id,
        type: type || 'milestone',
        title,
        description: description || '',
        amount: amount || null,
        due_date: due_date || null,
        owner_user_id: owner_user_id || p.userId,
        status: 'pending',
    }).returning('*');
    await createNotification({
        tenantId: p.tenantId,
        userId: owner_user_id || p.userId,
        type: 'contract_obligation',
        title: '新增合同履约节点',
        content: `节点「${title}」${due_date ? `应于 ${due_date} 前处理。` : '已创建。'}`,
        resourceType: 'contract_obligation',
        resourceId: row.id,
    });
    res.status(201).json({ item: row });
});

router.patch('/obligations/:id', async (req, res) => {
    const p = principal(req, res); if (!p) return;
    const { status } = req.body || {};
    const updates = { updated_at: db.fn.now() };
    if (status) updates.status = status;
    if (status === 'completed') updates.completed_at = db.fn.now();
    const count = await db('contract_obligations').where({ id: req.params.id, tenant_id: p.tenantId }).update(updates);
    if (!count) return res.status(404).json({ error: '履约节点不存在。' });
    res.json({ updated: true });
});

router.get('/notifications', async (req, res) => {
    const p = principal(req, res); if (!p) return;
    const query = db('notification_tasks').where({ tenant_id: p.tenantId, user_id: p.userId });
    if (req.query.status) query.andWhere('status', req.query.status);
    const rows = await query.orderBy('created_at', 'desc').limit(100);
    res.json({ items: rows });
});

router.patch('/notifications/:id/read', async (req, res) => {
    const p = principal(req, res); if (!p) return;
    await db('notification_tasks').where({ id: req.params.id, tenant_id: p.tenantId, user_id: p.userId }).update({
        status: 'read',
        read_at: db.fn.now(),
        updated_at: db.fn.now(),
    });
    res.json({ updated: true });
});

module.exports = router;
