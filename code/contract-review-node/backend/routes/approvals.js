/**
 * @file routes/approvals.js
 * @brief 企业级合同审批流接口：流程配置、提交审批、待办、审批动作。
 */
const express = require('express');
const db = require('../database');
const { getRequestTenantId } = require('../services/tenantContext');
const { getRequestUserId } = require('../services/contractAnalysis/auth');
const { validateContractAction } = require('../services/contractStateMachine');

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

const canHandleTask = (task, principal) => {
    if (task.assignee_user_id && Number(task.assignee_user_id) === Number(principal.userId)) return true;
    if (task.assignee_type === 'role' && task.assignee_value === principal.role) return true;
    return ['admin', 'legal_manager'].includes(principal.role);
};

const resolveFlowForContract = async (tenantId, contract) => {
    const pre = parseJsonSafe(contract.pre_analysis_data, {});
    const analysis = parseJsonSafe(contract.analysis_result || contract.analysis_partial_result, {});
    const severities = (analysis.dispute_points || []).map((item) => item.severity);
    const riskLevel = severities.includes('高') ? '高' : (severities.includes('中') ? '中' : '低');
    const contractType = pre.contract_type || '';
    const application = await db('contract_applications')
        .where({ tenant_id: tenantId, contract_id: contract.id })
        .orderBy('created_at', 'desc')
        .first();
    const assessment = await db('risk_assessments')
        .where({ tenant_id: tenantId, contract_id: contract.id, status: 'active' })
        .orderBy('assessed_at', 'desc')
        .first();
    const amount = Number(application?.amount || 0);
    const departmentId = contract.owner_department_id || contract.department_id || application?.department_id || null;

    const exact = await db('approval_flows')
        .where({ tenant_id: tenantId, is_active: true })
        .where((builder) => {
            builder.where({ contract_type: contractType }).orWhereNull('contract_type');
        })
        .where((builder) => {
            builder.where({ risk_level: riskLevel }).orWhereNull('risk_level');
        })
        .where((builder) => {
            builder.whereNull('min_amount').orWhere('min_amount', '<=', amount);
        })
        .where((builder) => {
            builder.whereNull('max_amount').orWhere('max_amount', '>=', amount);
        })
        .where((builder) => {
            builder.whereNull('department_id');
            if (departmentId) builder.orWhere('department_id', departmentId);
        })
        .where((builder) => {
            builder.whereNull('risk_conclusion');
            if (assessment?.conclusion) builder.orWhere('risk_conclusion', assessment.conclusion);
        })
        .orderByRaw('case when contract_type is null then 1 else 0 end')
        .orderByRaw('case when risk_level is null then 1 else 0 end')
        .orderByRaw('case when risk_conclusion is null then 1 else 0 end')
        .orderByRaw('case when department_id is null then 1 else 0 end')
        .orderByRaw('case when min_amount is null then 1 else 0 end')
        .first();
    if (exact) return exact;

    return {
        id: null,
        tenant_id: tenantId,
        name: '默认两级审批',
        steps: [
            { step_no: 1, name: '法务复核', assignee_type: 'role', assignee_value: 'legal_manager' },
            { step_no: 2, name: '业务负责人确认', assignee_type: 'role', assignee_value: 'reviewer' },
        ],
    };
};

const createPendingTaskForStep = async (trx, instance, step) => {
    await trx('approval_tasks').insert({
        tenant_id: instance.tenant_id,
        instance_id: instance.id,
        contract_id: instance.contract_id,
        step_no: step.step_no,
        assignee_type: step.assignee_type || 'role',
        assignee_value: step.assignee_value || 'legal_manager',
        assignee_user_id: step.assignee_user_id || null,
        status: 'pending',
    });
};

const appendTaskComment = (task, entry) => {
    const existing = task.comment ? `${task.comment}\n` : '';
    return `${existing}[${new Date().toISOString()}] ${entry}`;
};

const createNotification = async (trx, { tenantId, userId, type, title, content, resourceType, resourceId }) => {
    if (!userId) return;
    const existing = await trx('notification_tasks')
        .where({
            tenant_id: tenantId,
            user_id: userId,
            type,
            resource_type: resourceType || null,
            resource_id: resourceId || null,
            status: 'unread',
        })
        .first()
        .catch(() => null);
    if (existing) return;
    await trx('notification_tasks').insert({
        tenant_id: tenantId,
        user_id: userId,
        type,
        title,
        content: content || '',
        resource_type: resourceType || null,
        resource_id: resourceId || null,
        status: 'unread',
    }).catch(() => null);
};

const writeApprovalEvent = async (trx, { tenantId, instanceId, taskId, contractId, eventType, actorUserId, comment, metadata = {} }) => {
    await trx('approval_events').insert({
        tenant_id: tenantId,
        instance_id: instanceId || null,
        task_id: taskId || null,
        contract_id: contractId || null,
        event_type: eventType,
        actor_user_id: actorUserId || null,
        comment: comment || '',
        metadata: JSON.stringify(metadata || {}),
    }).catch(() => null);
};

router.get('/flows', async (req, res) => {
    const principal = requirePrincipal(req, res);
    if (!principal) return;
    const rows = await db('approval_flows')
        .where({ tenant_id: principal.tenantId })
        .orderBy('created_at', 'desc');
    res.json({ items: rows.map((row) => ({ ...row, steps: parseJsonSafe(row.steps, []) })) });
});

router.post('/flows', async (req, res) => {
    const principal = requirePrincipal(req, res);
    if (!principal) return;
    if (!['admin', 'legal_manager'].includes(principal.role)) {
        return res.status(403).json({ error: '仅管理员或法务负责人可配置审批流。' });
    }
    const { name, contract_type, risk_level, min_amount, max_amount, department_id, risk_conclusion, steps, is_default } = req.body || {};
    if (!name || !Array.isArray(steps) || steps.length === 0) {
        return res.status(400).json({ error: 'name 与 steps 必填。' });
    }
    const minAmount = min_amount === '' || min_amount == null ? null : Number(min_amount);
    const maxAmount = max_amount === '' || max_amount == null ? null : Number(max_amount);
    if ((minAmount != null && Number.isNaN(minAmount)) || (maxAmount != null && Number.isNaN(maxAmount))) {
        return res.status(400).json({ error: '金额条件必须是数字。' });
    }
    if (minAmount != null && maxAmount != null && minAmount > maxAmount) {
        return res.status(400).json({ error: '最小金额不能大于最大金额。' });
    }
    const normalizedSteps = steps.map((step, index) => ({
        step_no: Number(step.step_no || index + 1),
        name: step.name || `审批节点 ${index + 1}`,
        assignee_type: step.assignee_type || 'role',
        assignee_value: step.assignee_value || 'legal_manager',
        assignee_user_id: step.assignee_user_id || null,
    }));
    const [row] = await db('approval_flows').insert({
        tenant_id: principal.tenantId,
        name,
        contract_type: contract_type || null,
        risk_level: risk_level || null,
        min_amount: minAmount,
        max_amount: maxAmount,
        department_id: department_id || null,
        risk_conclusion: risk_conclusion || null,
        is_default: !!is_default,
        is_active: true,
        steps: JSON.stringify(normalizedSteps),
    }).returning('*');
    res.status(201).json({ item: { ...row, steps: normalizedSteps } });
});

router.post('/contracts/:contractId/submit', async (req, res) => {
    const principal = requirePrincipal(req, res);
    if (!principal) return;
    const contractId = Number(req.params.contractId);
    const contract = await db('contracts')
        .where({ id: contractId, user_id: principal.userId, tenant_id: principal.tenantId })
        .first();
    if (!contract) return res.status(404).json({ error: '合同不存在或无权提交审批。' });

    const running = await db('approval_instances')
        .where({ contract_id: contractId, tenant_id: principal.tenantId })
        .whereIn('status', ['running'])
        .first();
    if (running) return res.status(409).json({ error: '该合同已有运行中的审批流程。', instanceId: running.id });
    const stateResult = validateContractAction(contract, 'submit_approval');
    if (!stateResult.ok) return res.status(stateResult.status).json({ error: stateResult.error });

    const flow = await resolveFlowForContract(principal.tenantId, contract);
    const steps = parseJsonSafe(flow.steps, flow.steps || []);
    const firstStep = steps.sort((a, b) => Number(a.step_no) - Number(b.step_no))[0];
    if (!firstStep) return res.status(400).json({ error: '审批流没有有效节点。' });

    const result = await db.transaction(async (trx) => {
        const [instance] = await trx('approval_instances').insert({
            tenant_id: principal.tenantId,
            contract_id: contractId,
            flow_id: flow.id,
            initiator_user_id: principal.userId,
            status: 'running',
            current_step: firstStep.step_no,
            snapshot: JSON.stringify({ flow_name: flow.name, steps }),
        }).returning('*');
        await createPendingTaskForStep(trx, instance, firstStep);
        await writeApprovalEvent(trx, {
            tenantId: principal.tenantId,
            instanceId: instance.id,
            contractId,
            eventType: 'submitted',
            actorUserId: principal.userId,
            comment: '提交审批',
            metadata: { flow_name: flow.name, current_step: firstStep.step_no },
        });
        if (firstStep.assignee_user_id) {
            await createNotification(trx, {
                tenantId: principal.tenantId,
                userId: firstStep.assignee_user_id,
                type: 'approval_task',
                title: '新的合同审批任务',
                content: `合同「${contract.original_filename}」需要你审批。`,
                resourceType: 'approval_task',
                resourceId: instance.id,
            });
        }
        await trx('contracts').where({ id: contractId, tenant_id: principal.tenantId }).update({
            lifecycle_status: stateResult.target,
            approval_status: 'pending',
            updated_at: trx.fn.now(),
        });
        return instance;
    });
    res.status(202).json({ instanceId: result.id, status: 'running', current_step: result.current_step });
});

router.get('/tasks', async (req, res) => {
    const principal = requirePrincipal(req, res);
    if (!principal) return;
    const query = db('approval_tasks as t')
        .join('contracts as c', 'c.id', 't.contract_id')
        .where('t.tenant_id', principal.tenantId)
        .where('t.status', req.query.status || 'pending')
        .select('t.*', 'c.original_filename', 'c.lifecycle_status', 'c.approval_status');
    if (!['admin', 'legal_manager'].includes(principal.role)) {
        query.andWhere((builder) => {
            builder.where('t.assignee_user_id', principal.userId)
                .orWhere((roleBuilder) => roleBuilder.where('t.assignee_type', 'role').where('t.assignee_value', principal.role));
        });
    }
    const rows = await query.orderBy('t.created_at', 'asc');
    res.json({ items: rows });
});

router.get('/instances/:instanceId/events', async (req, res) => {
    const principal = requirePrincipal(req, res);
    if (!principal) return;
    const instance = await db('approval_instances')
        .where({ id: Number(req.params.instanceId), tenant_id: principal.tenantId })
        .first();
    if (!instance) return res.status(404).json({ error: '审批实例不存在。' });
    const isInitiator = Number(instance.initiator_user_id) === Number(principal.userId);
    if (!isInitiator && !['admin', 'legal_manager', 'risk_manager', 'auditor'].includes(principal.role)) {
        return res.status(403).json({ error: '无权查看审批轨迹。' });
    }
    const rows = await db('approval_events as e')
        .leftJoin('users as u', 'u.id', 'e.actor_user_id')
        .where('e.tenant_id', principal.tenantId)
        .where('e.instance_id', instance.id)
        .orderBy('e.created_at', 'asc')
        .select('e.*', 'u.username as actor_username', 'u.display_name as actor_display_name');
    res.json({ items: rows.map((row) => ({ ...row, metadata: parseJsonSafe(row.metadata, {}) })) });
});

router.post('/tasks/:taskId/decision', async (req, res) => {
    const principal = requirePrincipal(req, res);
    if (!principal) return;
    const taskId = Number(req.params.taskId);
    const { decision, comment } = req.body || {};
    if (!['approved', 'rejected'].includes(decision)) {
        return res.status(400).json({ error: 'decision 必须是 approved 或 rejected。' });
    }
    const task = await db('approval_tasks').where({ id: taskId, tenant_id: principal.tenantId }).first();
    if (!task || task.status !== 'pending') return res.status(404).json({ error: '待办不存在或已处理。' });
    if (!canHandleTask(task, principal)) return res.status(403).json({ error: '无权处理该审批任务。' });

    const result = await db.transaction(async (trx) => {
        await trx('approval_tasks').where({ id: taskId }).update({
            status: decision,
            comment: comment || '',
            assignee_user_id: principal.userId,
            acted_at: trx.fn.now(),
            updated_at: trx.fn.now(),
        });
        await writeApprovalEvent(trx, {
            tenantId: principal.tenantId,
            instanceId: task.instance_id,
            taskId,
            contractId: task.contract_id,
            eventType: decision,
            actorUserId: principal.userId,
            comment: comment || '',
            metadata: { step_no: task.step_no },
        });
        const instance = await trx('approval_instances').where({ id: task.instance_id }).first();
        const snapshot = parseJsonSafe(instance.snapshot, {});
        const steps = (snapshot.steps || []).sort((a, b) => Number(a.step_no) - Number(b.step_no));
        if (decision === 'rejected') {
            await trx('approval_instances').where({ id: instance.id }).update({ status: 'rejected', finished_at: trx.fn.now(), updated_at: trx.fn.now() });
            await trx('contracts').where({ id: task.contract_id, tenant_id: principal.tenantId }).update({ approval_status: 'rejected', lifecycle_status: 'revision', updated_at: trx.fn.now() });
            await createNotification(trx, {
                tenantId: principal.tenantId,
                userId: instance.initiator_user_id,
                type: 'approval_result',
                title: '合同审批已驳回',
                content: comment || '审批人驳回了合同审批。',
                resourceType: 'approval_instance',
                resourceId: instance.id,
            });
            return { status: 'rejected' };
        }
        const nextStep = steps.find((step) => Number(step.step_no) > Number(task.step_no));
        if (!nextStep) {
            await trx('approval_instances').where({ id: instance.id }).update({ status: 'approved', finished_at: trx.fn.now(), updated_at: trx.fn.now() });
            await trx('contracts').where({ id: task.contract_id, tenant_id: principal.tenantId }).update({ approval_status: 'approved', lifecycle_status: 'approved', updated_at: trx.fn.now() });
            await createNotification(trx, {
                tenantId: principal.tenantId,
                userId: instance.initiator_user_id,
                type: 'approval_result',
                title: '合同审批已通过',
                content: '合同审批流程已全部通过。',
                resourceType: 'approval_instance',
                resourceId: instance.id,
            });
            return { status: 'approved' };
        }
        await trx('approval_instances').where({ id: instance.id }).update({ current_step: nextStep.step_no, updated_at: trx.fn.now() });
        await createPendingTaskForStep(trx, instance, nextStep);
        if (nextStep.assignee_user_id) {
            await createNotification(trx, {
                tenantId: principal.tenantId,
                userId: nextStep.assignee_user_id,
                type: 'approval_task',
                title: '新的合同审批任务',
                content: `审批流程已流转到第 ${nextStep.step_no} 节点。`,
                resourceType: 'approval_task',
                resourceId: instance.id,
            });
        }
        return { status: 'running', current_step: nextStep.step_no };
    });
    res.json(result);
});

router.post('/tasks/:taskId/transfer', async (req, res) => {
    const principal = requirePrincipal(req, res);
    if (!principal) return;
    const taskId = Number(req.params.taskId);
    const { assignee_user_id, comment } = req.body || {};
    const targetUserId = Number(assignee_user_id);
    if (!Number.isInteger(targetUserId) || targetUserId <= 0) {
        return res.status(400).json({ error: 'assignee_user_id 必须是有效用户ID。' });
    }
    const task = await db('approval_tasks').where({ id: taskId, tenant_id: principal.tenantId }).first();
    if (!task || task.status !== 'pending') return res.status(404).json({ error: '待办不存在或已处理。' });
    if (!canHandleTask(task, principal)) return res.status(403).json({ error: '无权转办该审批任务。' });
    const target = await db('users').where({ id: targetUserId, tenant_id: principal.tenantId, status: 'active' }).first();
    if (!target) return res.status(404).json({ error: '目标用户不存在或不可用。' });
    await db('approval_tasks').where({ id: taskId }).update({
        assignee_type: 'user',
        assignee_value: target.username || String(target.id),
        assignee_user_id: target.id,
        comment: appendTaskComment(task, `由 ${principal.userId} 转办给 ${target.id}。${comment || ''}`),
        updated_at: db.fn.now(),
    });
    await db.transaction(async (trx) => {
        await writeApprovalEvent(trx, {
            tenantId: principal.tenantId,
            instanceId: task.instance_id,
            taskId,
            contractId: task.contract_id,
            eventType: 'transferred',
            actorUserId: principal.userId,
            comment: comment || '',
            metadata: { assignee_user_id: target.id },
        });
        await createNotification(trx, {
            tenantId: principal.tenantId,
            userId: target.id,
            type: 'approval_task',
            title: '审批任务已转办给你',
            content: comment || '请处理转办审批任务。',
            resourceType: 'approval_task',
            resourceId: taskId,
        });
    });
    res.json({ transferred: true, assignee_user_id: target.id });
});

router.post('/tasks/:taskId/urge', async (req, res) => {
    const principal = requirePrincipal(req, res);
    if (!principal) return;
    const taskId = Number(req.params.taskId);
    const { comment } = req.body || {};
    const task = await db('approval_tasks').where({ id: taskId, tenant_id: principal.tenantId }).first();
    if (!task || task.status !== 'pending') return res.status(404).json({ error: '待办不存在或已处理。' });
    const instance = await db('approval_instances').where({ id: task.instance_id, tenant_id: principal.tenantId }).first();
    const isInitiator = Number(instance?.initiator_user_id) === Number(principal.userId);
    if (!isInitiator && !['admin', 'legal_manager'].includes(principal.role)) {
        return res.status(403).json({ error: '仅发起人、管理员或法务负责人可催办。' });
    }
    await db('approval_tasks').where({ id: taskId }).update({
        comment: appendTaskComment(task, `催办：${comment || '请尽快处理'}`),
        updated_at: db.fn.now(),
    });
    await db.transaction(async (trx) => {
        await writeApprovalEvent(trx, {
            tenantId: principal.tenantId,
            instanceId: task.instance_id,
            taskId,
            contractId: task.contract_id,
            eventType: 'urged',
            actorUserId: principal.userId,
            comment: comment || '请尽快处理',
        });
        await createNotification(trx, {
            tenantId: principal.tenantId,
            userId: task.assignee_user_id,
            type: 'approval_urge',
            title: '合同审批催办',
            content: comment || '请尽快处理审批任务。',
            resourceType: 'approval_task',
            resourceId: taskId,
        });
    });
    res.json({ urged: true });
});

router.post('/instances/:instanceId/withdraw', async (req, res) => {
    const principal = requirePrincipal(req, res);
    if (!principal) return;
    const instanceId = Number(req.params.instanceId);
    const { reason } = req.body || {};
    const instance = await db('approval_instances').where({ id: instanceId, tenant_id: principal.tenantId }).first();
    if (!instance || instance.status !== 'running') return res.status(404).json({ error: '审批实例不存在或不可撤回。' });
    const canWithdraw = Number(instance.initiator_user_id) === Number(principal.userId) || ['admin', 'legal_manager'].includes(principal.role);
    if (!canWithdraw) return res.status(403).json({ error: '仅发起人、管理员或法务负责人可撤回。' });
    await db.transaction(async (trx) => {
        await trx('approval_instances').where({ id: instanceId }).update({
            status: 'withdrawn',
            finished_at: trx.fn.now(),
            updated_at: trx.fn.now(),
        });
        await trx('approval_tasks')
            .where({ instance_id: instanceId, status: 'pending' })
            .update({
                status: 'withdrawn',
                comment: reason || '发起人撤回',
                acted_at: trx.fn.now(),
                updated_at: trx.fn.now(),
            });
        await trx('contracts').where({ id: instance.contract_id, tenant_id: principal.tenantId }).update({
            approval_status: 'withdrawn',
            lifecycle_status: 'revision',
            updated_at: trx.fn.now(),
        });
        await writeApprovalEvent(trx, {
            tenantId: principal.tenantId,
            instanceId,
            contractId: instance.contract_id,
            eventType: 'withdrawn',
            actorUserId: principal.userId,
            comment: reason || '发起人撤回',
        });
    });
    res.json({ withdrawn: true });
});

module.exports = router;
